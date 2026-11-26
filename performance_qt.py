# -*- coding: utf-8 -*-
# performance_qt.py
"""
Optimisations de performance pour GestionDeclarations Qt.

Modules :
  - DeclarationLoader   : chargement lazy avec cache LRU
  - DBConnectionPool    : pool de sessions SQLAlchemy
  - QueryTimer          : profiling des requêtes lentes
  - TabLoadOptimizer    : chargement différé des onglets inactifs
"""
from __future__ import annotations
import logging
import time
import threading
from typing import Optional, Callable, Any
from contextlib import contextmanager

from PySide6.QtCore import QObject, Signal, QThreadPool, QRunnable, Slot

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Pool de connexions DB
# ─────────────────────────────────────────────────────────────────────────────
class DBConnectionPool:
    """
    Pool léger de sessions SQLAlchemy.
    Évite de créer/détruire une session à chaque opération.

    Usage :
        pool = DBConnectionPool(engine, pool_size=3)
        with pool.acquire() as session:
            ...
    """

    def __init__(self, engine, pool_size: int = 3):
        from sqlalchemy.orm import sessionmaker
        self._factory = sessionmaker(bind=engine)
        self._pool_size = pool_size
        self._available: list = []
        self._lock = threading.Lock()
        self._stats = {"hits": 0, "misses": 0, "total": 0}

    def _create_session(self):
        session = self._factory()
        session.expire_on_commit = False   # évite le re-fetch après commit
        return session

    @contextmanager
    def acquire(self):
        """Acquiert la ressource pour utilisation."""
        with self._lock:
            session = self._available.pop() if self._available else None
            if session:
                self._stats["hits"] += 1
            else:
                session = self._create_session()
                self._stats["misses"] += 1
            self._stats["total"] += 1

        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            try:
                session.expunge_all()
                with self._lock:
                    if len(self._available) < self._pool_size:
                        self._available.append(session)
                    else:
                        session.close()
            except Exception as e:
                logger.debug(f"SessionPool.release: {e}")

    def stats(self) -> dict:
        """Retourne les statistiques de performance."""
        return {**self._stats,
                "pool_available": len(self._available),
                "hit_rate": (self._stats["hits"] / max(1, self._stats["total"])) * 100}

    def close_all(self):
        """Ferme toutes les ressources et connexions ouvertes."""
        with self._lock:
            for s in self._available:
                try: s.close()
                except Exception: pass
            self._available.clear()


# ─────────────────────────────────────────────────────────────────────────────
# Cache de déclarations (LRU)
# ─────────────────────────────────────────────────────────────────────────────
class DeclarationCache:
    """
    Cache LRU pour les déclarations chargées.
    Invalide automatiquement après écriture.

    Usage :
        cache = DeclarationCache(maxsize=10)
        decl  = cache.get(session, decl_id)
        cache.invalidate(decl_id)
    """

    def __init__(self, maxsize: int = 10):
        self._cache: dict[int, Any] = {}
        self._order: list[int] = []
        self._maxsize = maxsize
        self._lock = threading.Lock()
        self._hits = self._misses = 0

    def get(self, session, decl_id: int,
            loader: Optional[Callable] = None) -> Any:
        """Retourne la valeur associée à la clé, ou None si absente."""
        with self._lock:
            if decl_id in self._cache:
                self._hits += 1
                self._order.remove(decl_id)
                self._order.append(decl_id)
                return self._cache[decl_id]

        self._misses += 1
        if loader:
            obj = loader(session, decl_id)
        else:
            obj = self._default_load(session, decl_id)

        if obj is not None:
            with self._lock:
                self._cache[decl_id] = obj
                self._order.append(decl_id)
                while len(self._order) > self._maxsize:
                    evict = self._order.pop(0)
                    self._cache.pop(evict, None)
        return obj

    @staticmethod
    def _default_load(session, decl_id: int):
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload, selectinload
            return (session.query(DeclarationMensuelle)
                    .options(
                        joinedload(DeclarationMensuelle.societe),
                        joinedload(DeclarationMensuelle.tfp),
                        joinedload(DeclarationMensuelle.foprolos),
                        joinedload(DeclarationMensuelle.tva),
                        joinedload(DeclarationMensuelle.droit_consommation),
                        joinedload(DeclarationMensuelle.taxes_municipales),
                        selectinload(DeclarationMensuelle.retenue_source),
                        selectinload(DeclarationMensuelle.autres_taxes_ca),
                        selectinload(DeclarationMensuelle.factures_vente),
                        selectinload(DeclarationMensuelle.factures_achat),
                    )
                    .filter_by(id=decl_id).first())
        except Exception as e:
            logger.error(f"DeclarationCache._default_load: {e}")
            return None

    def invalidate(self, decl_id: int):
        """Invalide le cache pour forcer un rechargement."""
        with self._lock:
            self._cache.pop(decl_id, None)
            if decl_id in self._order:
                self._order.remove(decl_id)

    def clear(self):
        """Réinitialise les champs du formulaire."""
        with self._lock:
            self._cache.clear()
            self._order.clear()

    def stats(self) -> dict:
        """Retourne les statistiques de performance."""
        total = self._hits + self._misses
        return {
            "hits":     self._hits,
            "misses":   self._misses,
            "hit_rate": round(self._hits / max(1, total) * 100, 1),
            "size":     len(self._cache),
        }


# ─────────────────────────────────────────────────────────────────────────────
# Timer de requêtes (profiling)
# ─────────────────────────────────────────────────────────────────────────────
class QueryTimer:
    """
    Décorateur / contextmanager pour mesurer le temps des requêtes.
    Log automatiquement les requêtes > seuil_ms.

    Usage :
        timer = QueryTimer(seuil_ms=100)

        with timer.measure("chargement TVA"):
            ...

        @timer.profile
        def ma_fonction():
            ...
    """

    def __init__(self, seuil_ms: float = 100.0, name: str = "QueryTimer"):
        self._seuil = seuil_ms
        self._name  = name
        self._records: list[tuple[str, float]] = []

    @contextmanager
    def measure(self, label: str = "query"):
        """Mesure le temps d'exécution d'une opération."""
        t0 = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000
            self._records.append((label, elapsed_ms))
            if elapsed_ms > self._seuil:
                logger.warning(
                    f"[{self._name}] SLOW ({elapsed_ms:.1f}ms > "
                    f"{self._seuil}ms) : {label}")
            else:
                logger.debug(f"[{self._name}] {label} : {elapsed_ms:.1f}ms")

    def profile(self, func: Callable) -> Callable:
        """Décorateur."""
        def wrapper(*args, **kwargs):
            """Wrapper de la fonction décorée."""
            with self.measure(func.__qualname__):
                return func(*args, **kwargs)
        wrapper.__name__ = func.__name__
        return wrapper

    def report(self) -> str:
        """Génère un rapport des métriques de performance."""
        if not self._records:
            return f"[{self._name}] Aucune mesure."
        total = sum(t for _, t in self._records)
        slow  = [(l, t) for l, t in self._records if t > self._seuil]
        lines = [f"[{self._name}] Rapport ({len(self._records)} requêtes, "
                 f"total {total:.1f}ms)"]
        if slow:
            lines.append(f"  ⚠️  {len(slow)} requête(s) lente(s) :")
            for lbl, t in sorted(slow, key=lambda x: -x[1])[:10]:
                lines.append(f"    {t:.1f}ms — {lbl}")
        return "\n".join(lines)

    def reset(self):
        """Réinitialise les compteurs de performance."""
        self._records.clear()


# ─────────────────────────────────────────────────────────────────────────────
# Chargement asynchrone des onglets
# ─────────────────────────────────────────────────────────────────────────────
class _AsyncLoader(QRunnable):
    """Tâche de fond pour charger les données d'un onglet."""

    class Signals(QObject):
        done    = Signal(object)   # data chargée
        error   = Signal(str)

    def __init__(self, loader_fn: Callable, *args, **kwargs):
        super().__init__()
        self.loader_fn = loader_fn
        self.args      = args
        self.kwargs    = kwargs
        self.signals   = _AsyncLoader.Signals()

    @Slot()
    def run(self):
        """Exécute la tâche ou l'opération courante."""
        try:
            result = self.loader_fn(*self.args, **self.kwargs)
            self.signals.done.emit(result)
        except Exception as e:
            logger.error(f"_AsyncLoader: {e}")
            self.signals.error.emit(str(e))


class TabLoadOptimizer:
    """
    Charge les données des onglets en arrière-plan.
    Évite le blocage de l'UI lors du changement de déclaration.

    Usage :
        optimizer = TabLoadOptimizer()
        optimizer.schedule(tva_widget.load_data, decl)
        optimizer.schedule(retenues_widget.load_data, decl)
    """

    def __init__(self, max_threads: int = 2):
        self._pool = QThreadPool.globalInstance()
        self._pool.setMaxThreadCount(max_threads)
        self._pending = 0
        self._lock    = threading.Lock()

    def schedule(self, loader_fn: Callable, *args,
                 on_done: Optional[Callable] = None,
                 on_error: Optional[Callable] = None,
                 **kwargs):
        """Planifie un chargement en arrière-plan."""
        task = _AsyncLoader(loader_fn, *args, **kwargs)
        if on_done:
            task.signals.done.connect(on_done)
        if on_error:
            task.signals.error.connect(on_error)
        task.signals.done.connect(lambda _: self._dec())
        task.signals.error.connect(lambda _: self._dec())
        with self._lock:
            self._pending += 1
        self._pool.start(task)

    def schedule_all(self, tasks: list[tuple[Callable, tuple]]):
        """
        Planifie plusieurs chargements.
        tasks = [(loader_fn, (arg1, arg2, ...)), ...]
        """
        for fn, args in tasks:
            self.schedule(fn, *args)

    def _dec(self):
        with self._lock:
            self._pending = max(0, self._pending - 1)

    @property
    def is_busy(self) -> bool:
        """Retourne True si le thread est actuellement actif."""
        return self._pending > 0

    def wait(self, timeout_ms: int = 5000):
        """Attend que toutes les tâches soient terminées."""
        self._pool.waitForDone(timeout_ms)


# ─────────────────────────────────────────────────────────────────────────────
# Singleton global des outils de performance
# ─────────────────────────────────────────────────────────────────────────────
_timer   = QueryTimer(seuil_ms=150, name="GestionDecl")
_cache   = DeclarationCache(maxsize=8)
_loader  = TabLoadOptimizer(max_threads=2)


def get_timer()  -> QueryTimer:
    """Retourne le timer de performance global."""
    return _timer

def get_cache()  -> DeclarationCache:
    """Retourne le cache de déclarations global."""
    return _cache

def get_loader() -> TabLoadOptimizer:
    """Retourne l'optimiseur de chargement des onglets."""
    return _loader


def optimized_load_declaration(db_manager, decl_id: int) -> Any:
    """
    Charge une déclaration avec cache + profiling.
    Remplace les appels directs à session.query(DeclarationMensuelle).
    """
    with _timer.measure(f"load_declaration({decl_id})"):
        session = db_manager.get_session()
        if not session:
            return None
        try:
            return _cache.get(session, decl_id)
        finally:
            session.close()


def invalidate_declaration(decl_id: int):
    """À appeler après toute modification d'une déclaration."""
    _cache.invalidate(decl_id)


def load_tabs_async(tab_widgets: list, declaration) -> None:
    """
    Charge tous les onglets en parallèle après changement de déclaration.

    Usage dans startup_fix_qt.py :
        main_win.declaration_loaded.connect(
            lambda d: load_tabs_async(all_tab_widgets, d))
    """
    tasks = [(w.load_data, (declaration,)) for w in tab_widgets
             if hasattr(w, 'load_data')]
    _loader.schedule_all(tasks)
