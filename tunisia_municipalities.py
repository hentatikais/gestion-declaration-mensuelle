# -*- coding: utf-8 -*-
"""
Référentiel officiel des 350 municipalités tunisiennes classées par gouvernorat (24 gouvernorats, codification INS).
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

# (code_gouv, nom_gouv_fr, nom_gouv_ar, [(code_mun, nom_mun_fr, nom_mun_ar), ...])
_GOUVERNORATS_RAW: List[Tuple[str, str, str, List[Tuple[str, str, str]]]] = [
    ("11", "Tunis", "تونس", [
        ("1111", "Tunis Ville", "تونس العاصمة"),
        ("1112", "Le Bardo", "باردو"),
        ("1113", "El Kram", "الكرم"),
        ("1114", "La Goulette", "حلق الوادي"),
        ("1115", "Carthage", "قرطاج"),
        ("1116", "Sidi Bou Said", "سيدي بوسعيد"),
        ("1117", "La Marsa", "المرسى"),
        ("1118", "Sidi Hassine", "سيدي حسين"),
    ]),
    ("12", "Ariana", "أريانة", [
        ("1211", "Ariana", "أريانة"),
        ("1212", "Soukra", "سكرة"),
        ("1213", "Raoued", "رواد"),
        ("1214", "Kalaat El Andalos", "قلعة الأندلس"),
        ("1215", "Sidi Thabet", "سيدي ثابت"),
        ("1216", "Ettadhamen", "التضامن"),
        ("1217", "El Mnihla", "المنيهلة"),
    ]),
    ("13", "Ben Arous", "بن عروس", [
        ("1311", "Ben Arous", "بن عروس"),
        ("1312", "El Mourouj", "المروج"),
        ("1313", "Hammam Lif", "حمام الأنف"),
        ("1314", "Hammam Chott", "حمام الشط"),
        ("1315", "Bou Mhel El Bassatine", "بومهل البساتين"),
        ("1316", "Ez-Zahra", "الزهراء"),
        ("1317", "Rades", "رادس"),
        ("1318", "Megrine", "مقرين"),
        ("1319", "Mhamedia", "المحمدية"),
        ("1320", "Mornag", "مرناق"),
        ("1321", "Khelidia", "الخليدية"),
        ("1322", "Fouchana", "فوشانة"),
        ("1323", "Naassen", "نعسان"),
    ]),
    ("14", "Manouba", "منوبة", [
        ("1411", "Mannouba", "منوبة"),
        ("1412", "Denden", "الدندان"),
        ("1413", "Douar Hicher", "دوار هيشر"),
        ("1414", "Oued Ellil", "وادي الليل"),
        ("1415", "Mornaguia", "المرناقية"),
        ("1416", "Borj El Amri", "برج العامري"),
        ("1417", "Djedaida", "الجديدة"),
        ("1418", "Tebourba", "طبربة"),
        ("1419", "El Battan", "البطان"),
        ("1420", "El Bassatine", "البساتين"),
    ]),
    ("15", "Nabeul", "نابل", [
        ("1511", "Nabeul", "نابل"),
        ("1512", "Dar Chaabane El Fehri", "دار شعبان الفهري"),
        ("1513", "Beni Khiar", "بني خيار"),
        ("1514", "El Mâamoura", "المعمورة"),
        ("1515", "Somaâ", "الصمعة"),
        ("1516", "Korba", "قربة"),
        ("1517", "Tazarka", "تازركة"),
        ("1518", "Menzel Temime", "منزل تميم"),
        ("1519", "Menzel Horr", "منزل حر"),
        ("1520", "El Mida", "الميدة"),
        ("1521", "Kelibia", "قليبية"),
        ("1522", "Azmour", "أزمور"),
        ("1523", "Hammam El Guezaz", "حمام الأغزاز"),
        ("1524", "Dar Allouch", "دار علوش"),
        ("1525", "El Haouaria", "الهوارية"),
        ("1526", "Takelsa", "تاكلسة"),
        ("1527", "Soliman", "سليمان"),
        ("1528", "Korbous", "قربص"),
        ("1529", "Menzel Bou Zelfa", "منزل بوزلفة"),
        ("1530", "Beni Khalled", "بني خلاد"),
        ("1531", "Zaouiet Djedidi", "زاوية الجديدي"),
        ("1532", "Grombalia", "قرمبالية"),
        ("1533", "Bou Argoub", "بوعرقوب"),
        ("1534", "Hammamet", "الحمامات"),
        ("1535", "Fondek Ejedid - Es Selten", "فندق الجديد - سلتان"),
        ("1536", "Tazegrane Boukrim Zaouiet Mgaiez", "تزغران بوكريم زاوية المقايز"),
        ("1537", "Sidi Jedidi", "سيدي الجديدي"),
        ("1538", "Echerifet Boucharray", "الشريفات بوشراي"),
    ]),
    ("16", "Zaghouan", "زغوان", [
        ("1611", "Zaghouan", "زغوان"),
        ("1612", "Ez-Zeriba", "الزريبة"),
        ("1613", "Bir Mchergua", "بئر مشارقة"),
        ("1614", "Jebel Oust", "جبل الوسط"),
        ("1615", "El Fahs", "الفحص"),
        ("1616", "En-Nadhour", "الناظور"),
        ("1617", "Saouaf", "صواف"),
        ("1618", "El Amaiem", "العمايم"),
    ]),
    ("17", "Bizerte", "بنزرت", [
        ("1711", "Bizerte", "بنزرت"),
        ("1712", "Sedjnane", "سجنان"),
        ("1713", "Mateur", "ماطر"),
        ("1714", "Menzel Bourguiba", "منزل بورقيبة"),
        ("1715", "Tinja", "تينجة"),
        ("1716", "Ghar El Meleh", "غار الملح"),
        ("1717", "Ousja", "عوسجة"),
        ("1718", "Menzel Djemil", "منزل جميل"),
        ("1719", "Menzel Abderrahmen", "منزل عبد الرحمان"),
        ("1720", "El Alia", "العالية"),
        ("1721", "Ras El Djebel", "راس الجبل"),
        ("1722", "Metline", "الماتلين"),
        ("1723", "Rafraf", "رفراف"),
        ("1724", "Utique", "أوتيك"),
        ("1725", "Joumine", "جومين"),
        ("1726", "Ghzala", "غزالة"),
        ("1727", "El Hchachna", "الحشاشنة"),
    ]),
    ("21", "Béja", "باجة", [
        ("2111", "Béja", "باجة"),
        ("2112", "El Mâagoula", "المعقولة"),
        ("2113", "Zahret Medien", "زهرة مدين"),
        ("2114", "Nefza", "نفزة"),
        ("2115", "Teboursouk", "تبرسق"),
        ("2116", "Testour", "تستور"),
        ("2117", "Goubellat", "قبلاط"),
        ("2118", "Medjez El Bab", "مجاز الباب"),
        ("2119", "Tibar", "تيبار"),
        ("2120", "Ouechtata - El Jamila", "وشتاتة الجميلة"),
        ("2121", "Sidi Ismail", "سيدي إسماعيل"),
        ("2122", "Slouguia", "السلوقية"),
    ]),
    ("22", "Jendouba", "جندوبة", [
        ("2211", "Jendouba", "جندوبة"),
        ("2212", "Bou Salem", "بوسالم"),
        ("2213", "Tabarka", "طبرقة"),
        ("2214", "Ain Draham", "عين دراهم"),
        ("2215", "Fernana", "فرنانة"),
        ("2216", "Beni Mtir", "بني مطير"),
        ("2217", "Ghardimaou", "غار الدماء"),
        ("2218", "Oued Meliz", "وادي مليز"),
        ("2219", "Balta - Bouaouene", "بلطة بوعوان"),
        ("2220", "Souk Es-Sabet", "سوق السبت"),
        ("2221", "El Golaa - El Maaden - Forgassen", "القلعة - المعدن - فرقصان"),
        ("2222", "Jaouaouada", "الجواودة"),
        ("2223", "Tabarka Nouvelle", "طبرقة الجديدة"),
        ("2224", "Hammem Bourguiba", "حمام بورقيبة"),
    ]),
    ("23", "Kef", "الكاف", [
        ("2311", "Le Kef", "الكاف"),
        ("2312", "Nebeur", "نبر"),
        ("2313", "Touiref", "الطويرف"),
        ("2314", "Sakiet Sidi Youssef", "ساقية سيدي يوسف"),
        ("2315", "Tajerouine", "تاجروين"),
        ("2316", "Menzel Salem", "منزل سالم"),
        ("2317", "Kalâat Snan", "قلعة السنان"),
        ("2318", "Kalâat Khasba", "القلعة الخصباء"),
        ("2319", "Djerissa", "الجريصة"),
        ("2320", "El Ksour", "القصور"),
        ("2321", "Dahmani", "الدهماني"),
        ("2322", "Es-Sers", "السرس"),
        ("2323", "Zâafrane - Dyr El Kef", "الزعفران - دير الكاف"),
        ("2324", "Bahra", "بهرة"),
        ("2325", "El Marja", "المرجى"),
    ]),
    ("24", "Siliana", "سليانة", [
        ("2411", "Siliana", "سليانة"),
        ("2412", "Bou Arada", "بوعرادة"),
        ("2413", "Gaâfour", "قعفور"),
        ("2414", "El Krib", "الكريب"),
        ("2415", "Sidi Bourouis", "سيدي بورويس"),
        ("2416", "Makthar", "مكثر"),
        ("2417", "Er-Rouhia", "الروحية"),
        ("2418", "Kesra", "كسرى"),
        ("2419", "Bargou", "برقو"),
        ("2420", "El Aroussa", "العروسة"),
        ("2421", "Sidi Morched", "سيدي مرشد"),
        ("2422", "El Hababsa", "الحبابسة"),
    ]),
    ("31", "Sousse", "سوسة", [
        ("3111", "Sousse", "سوسة"),
        ("3112", "Ksibet Sousse et Thrayet", "قصيبة سوسة والثريات"),
        ("3113", "Ezzouhour (Sousse)", "الزهور - سوسة"),
        ("3114", "Zaouiet Sousse", "زاوية سوسة"),
        ("3115", "Hammam Sousse", "حمام سوسة"),
        ("3116", "Akouda", "أكودة"),
        ("3117", "Kalâa Kébira", "القلعة الكبرى"),
        ("3118", "Sidi Bou Ali", "سيدي بوعلي"),
        ("3119", "Hergla", "هرقلة"),
        ("3120", "Enfidha", "النفيضة"),
        ("3121", "Bouficha", "بوفيشة"),
        ("3122", "Sidi El Heni", "سيدي الهاني"),
        ("3123", "M'Saken", "مساكن"),
        ("3124", "Kalâa Seghira", "القلعة الصغرى"),
        ("3125", "Messâdine", "المسعدين"),
        ("3126", "Kandar", "كندار"),
        ("3127", "Gerimet Hicher", "القريمات هيشر"),
        ("3128", "Chott Meriam", "شط مريم"),
    ]),
    ("32", "Monastir", "المنستير", [
        ("3211", "Monastir", "المنستير"),
        ("3212", "Khenis", "خنيس"),
        ("3213", "Ouerdanine", "الوردانين"),
        ("3214", "Sahline Môotmar", "الساحلين معتمر"),
        ("3215", "Sidi Ameur Mesjed Issa", "سيدي عامر مسجد عيسى"),
        ("3216", "Zermadine", "زرمدين"),
        ("3217", "Beni Hassen", "بني حسان"),
        ("3218", "Ghnada", "غنادة"),
        ("3219", "Djammel", "جمال"),
        ("3220", "Menzel Kamel", "منزل كامل"),
        ("3221", "Zouiet Kontoch", "زاوية قنطش"),
        ("3222", "Bembla Manara", "بنبلة المنارة"),
        ("3223", "Menzel En-Nour", "منزل نور"),
        ("3224", "El Masdour", "المصدور منزل حرب"),
        ("3225", "Moknine", "مكنين"),
        ("3226", "Sidi Bennour", "سيدي بنور"),
        ("3227", "Menzel Farsi", "منزل فارسي"),
        ("3228", "Amiret El Fhoul", "عميرة الفحول"),
        ("3229", "Amiret Touazra", "عميرة التوازرة"),
        ("3230", "Amirat Hojjaj", "عميرة الحجاج"),
        ("3231", "Cherahil", "الشراحيل"),
        ("3232", "Bekalta", "البقالطة"),
        ("3233", "Teboulba", "طبلبة"),
        ("3234", "Ksar Helal", "قصر هلال"),
        ("3235", "Ksibt El Mediouni", "قصيبة المديوني"),
        ("3236", "Benen Bodher", "بنان بوضر"),
        ("3237", "Touza", "طوزة"),
        ("3238", "Sayada", "صيادة"),
        ("3239", "Lamta", "لمطة"),
        ("3240", "Bou-Hajar", "بوحجر"),
        ("3241", "Menzel Hayet", "منزل حياة"),
    ]),
    ("33", "Mahdia", "المهدية", [
        ("3311", "Mahdia", "المهدية"),
        ("3312", "Réjiche", "رجيش"),
        ("3313", "Bou Merdes", "بومرداس"),
        ("3314", "Ouled Chamekh", "أولاد الشامخ"),
        ("3315", "Chorbane", "شربان"),
        ("3316", "Hebira", "هبيرة"),
        ("3317", "Essouassi", "السواسي"),
        ("3318", "El Djem", "الجم"),
        ("3319", "Kerker", "كركر"),
        ("3320", "Chebba", "الشابة"),
        ("3321", "Melloulech", "ملولش"),
        ("3322", "Sidi Alouane", "سيدي علوان"),
        ("3323", "Ksour Essef", "قصور الساف"),
        ("3324", "El Bradâa", "البرادعة"),
        ("3325", "Sidi Zid-Ouled Moulahem", "سيدي زيد - أولاد مولاهم"),
        ("3326", "El Hekaima", "الحكايمة"),
        ("3327", "Talalsa", "التلالسة"),
        ("3328", "Zalba", "زالبة"),
    ]),
    ("34", "Sfax", "صفاقس", [
        ("3411", "Sfax", "صفاقس"),
        ("3412", "Sakiet Ezzit", "ساقية الزيت"),
        ("3413", "Chihia", "الشيحية"),
        ("3414", "Sakiet Eddaier", "ساقية الدائر"),
        ("3415", "Gremda", "قرمدة"),
        ("3416", "El Ain", "العين"),
        ("3417", "Tina", "طينة"),
        ("3418", "Agareb", "عقارب"),
        ("3419", "Djebeniana", "جبنيانة"),
        ("3420", "El Hencha", "الحنشة"),
        ("3421", "Menzel Chaker", "منزل شاكر"),
        ("3422", "El Gheraiba", "الغريبة"),
        ("3423", "Bir Ali Ben Khelifa", "بئر علي بن خليفة"),
        ("3424", "Skhira", "الصخيرة"),
        ("3425", "Mahrès", "المحرس"),
        ("3426", "Kerkennah", "قرقنة"),
        ("3427", "El Amra", "العامرة"),
        ("3428", "El Aouabed-Khazanet", "العوابد - الخزانات"),
        ("3429", "Bir Ali Nord", "بئر علي الشمالية"),
        ("3430", "El Hajeb", "الحاجب"),
        ("3431", "Hzag-Ellouza", "الحزق - اللوزة"),
        ("3432", "Ennour - Sfax", "النور - صفاقس"),
        ("3433", "En-Nacer", "النصر"),
    ]),
    ("41", "Kairouan", "القيروان", [
        ("4111", "Kairouan", "القيروان"),
        ("4112", "Echbika", "الشبيكة"),
        ("4113", "Sbikha", "السبيخة"),
        ("4114", "El Oueslatia", "الوسلاتية"),
        ("4115", "Ain Djeloula", "عين جلولة"),
        ("4116", "Haffouz", "حفوز"),
        ("4117", "El Alâa", "العلا"),
        ("4118", "Hajeb El Ayoun", "حاجب العيون"),
        ("4119", "Nasrallah", "نصر الله"),
        ("4120", "Menzel Mehiri", "منزل مهيري"),
        ("4121", "Echrarda", "الشراردة"),
        ("4122", "Bouhajla", "بوحجلة"),
        ("4123", "Sisseb-Ed-Dheriaat", "سيسب - الذريعات"),
        ("4124", "Jehina", "جهينة"),
        ("4125", "Rakada", "رقادة"),
        ("4126", "Abida", "عبيدة"),
        ("4127", "Chwayhia", "الشوايحية"),
        ("4128", "El Aîn El Beidha", "العين البيضاء"),
        ("4129", "Chaouachi", "الشواشي"),
    ]),
    ("42", "Kasserine", "القصرين", [
        ("4211", "Kasserine", "القصرين"),
        ("4212", "Sbeitla", "سبيطلة"),
        ("4213", "Sbiba", "سبيبة"),
        ("4214", "Djedeliane", "جدليان"),
        ("4215", "Thala", "تالة"),
        ("4216", "Hidra", "حيدرة"),
        ("4217", "Foussana", "فوسانة"),
        ("4218", "Feriana", "فريانة"),
        ("4219", "Telept", "تلابت"),
        ("4220", "Majel Bel Abbes", "ماجل بالعباس"),
        ("4221", "El Ayoun", "العيون"),
        ("4222", "Hassi El Farid", "حاسي الفريد"),
        ("4223", "Ez-Zouhour (Kasserine)", "الزهور - القصرين"),
        ("4224", "En-Nour - Kasserine", "النور - القصرين"),
        ("4225", "Ech-Charayaa - Machrek Ech-Chams", "الشرائع - مشرق الشمس"),
        ("4226", "Er-Rakhmet", "الرخمات"),
        ("4227", "Ain El Khemaissia", "عين الخمايسية"),
        ("4228", "Khmouda", "خمودة"),
        ("4229", "Bouzguam", "بوزقام"),
    ]),
    ("43", "Sidi Bouzid", "سيدي بوزيد", [
        ("4311", "Sidi Bouzid", "سيدي بوزيد"),
        ("4312", "Djelma", "جلمة"),
        ("4313", "Cebalet", "سبالة"),
        ("4314", "Bir El Hafey", "بئر الحفي"),
        ("4315", "Sidi Ali Ben Aoun", "سيدي علي بن عون"),
        ("4316", "Menzel Bouzaine", "منزل بوزيان"),
        ("4317", "Meknassy", "المكناسي"),
        ("4318", "Mezzouna", "المزونة"),
        ("4319", "Regueb", "الرقاب"),
        ("4320", "Ouled Haffouz", "أولاد حفوز"),
        ("4321", "Essaaida", "السعيدة"),
        ("4322", "Souk Jedid", "سوق الجديد"),
        ("4323", "El Assouada", "الأسودة"),
        ("4324", "Faiedh Bennour", "الفائض بنور"),
        ("4325", "Batten El Ghézel", "باطن الغزال"),
        ("4326", "Rahal", "رحال"),
        ("4327", "El Mansoura", "المنصورة"),
    ]),
    ("51", "Gabès", "قابس", [
        ("5111", "Gabès", "قابس"),
        ("5112", "Chenini Nahal", "شنني النحال"),
        ("5113", "Ghanouch", "غنوش"),
        ("5114", "El Metouia", "المطوية"),
        ("5115", "Ouedhref", "وذرف"),
        ("5116", "El Hamma", "الحامة"),
        ("5117", "Matmata", "مطماطة القديمة"),
        ("5118", "Nouvelle Matmata", "مطماطة الجديدة"),
        ("5119", "Mareth", "مارث"),
        ("5120", "Ezzarat", "الزارات"),
        ("5121", "Menzel El Habib", "منزل الحبيب"),
        ("5122", "Bou-Chemma", "بوشمة"),
        ("5123", "Teboulbou", "تبلبو"),
        ("5124", "Hamma Ouest", "الحامة الغربية"),
        ("5125", "Kattana", "كتانة"),
        ("5126", "Dkhilet Toujane", "دخيلة توجان"),
    ]),
    ("52", "Médenine", "مدنين", [
        ("5211", "Médenine", "مدنين"),
        ("5212", "Beni Khedache", "بني خداش"),
        ("5213", "Ben Guerdane", "بن قردان"),
        ("5214", "Zarzis", "جرجيس"),
        ("5215", "Djerba Houmet Souk", "جربة حومة السوق"),
        ("5216", "Djerba Midoun", "جربة ميدون"),
        ("5217", "Djerba Ajim", "جربة أجيم"),
        ("5218", "Sidi Makhlouf", "سيدي مخلوف"),
        ("5219", "Zarzis Nord", "جرجيس الشمالية"),
        ("5220", "Bou-Ghrara", "بوغرارة"),
    ]),
    ("53", "Tataouine", "تطاوين", [
        ("5311", "Tataouine", "تطاوين"),
        ("5312", "Bir Lahmar", "بئر الأحمر"),
        ("5313", "Ghomrassen", "غمراسن"),
        ("5314", "Dhehiba", "ذهيبة"),
        ("5315", "Remada", "رمادة"),
        ("5316", "Smar", "الصمار"),
        ("5317", "Tataouine Sud", "تطاوين الجنوبية"),
    ]),
    ("61", "Gafsa", "قفصة", [
        ("6111", "Gafsa", "قفصة"),
        ("6112", "El Ksar", "القصر"),
        ("6113", "Moularès", "أم العرائس"),
        ("6114", "Redeyef", "الرديف"),
        ("6115", "Metlaoui", "المتلوي"),
        ("6116", "Mdhila", "المظيلة"),
        ("6117", "Guetar", "القطار"),
        ("6118", "Sned", "السند"),
        ("6119", "Belkhir", "بلخير"),
        ("6120", "Sidi Aich", "سيدي عيش"),
        ("6121", "Lala", "لالة"),
        ("6122", "Sidi Boubaker", "سيدي بوبكر"),
        ("6123", "Zanouch", "زانوش"),
    ]),
    ("62", "Tozeur", "توزر", [
        ("6211", "Tozeur", "توزر"),
        ("6212", "Deguech", "دقاش"),
        ("6213", "Hamet Jerid", "حامة الجريد"),
        ("6214", "Nefta", "نفطة"),
        ("6215", "Tameghza", "تمغزة"),
        ("6216", "Hazoua", "حزوة"),
    ]),
    ("63", "Kébili", "قبلي", [
        ("6311", "Kébili", "قبلي"),
        ("6312", "Jemna", "جمنة"),
        ("6313", "Douz", "دوز"),
        ("6314", "El Golâa", "القلعة"),
        ("6315", "Souk El Ahad", "سوق الأحد"),
        ("6316", "Faouar", "الفوار"),
        ("6317", "Rejim Maatoug", "رجيم معتوق"),
        ("6318", "Bechelli - Jersine - El Blidete", "بشلي - جرسين - البليدات"),
        ("6319", "Bèchri - Fatnassa", "بشري - فطناسة"),
    ]),
]

GOUVERNORATS_TUNISIE: List[str] = [g_fr for _cg, g_fr, _g_ar, _muns in _GOUVERNORATS_RAW]

MUNICIPALITES_PAR_GOUVERNORAT: Dict[str, List[str]] = {
    g_fr: [m_fr for _cm, m_fr, _m_ar in muns]
    for _cg, g_fr, _g_ar, muns in _GOUVERNORATS_RAW
}

MUNICIPALITES_TUNISIE: List[str] = [
    m_fr
    for _cg, _g_fr, _g_ar, muns in _GOUVERNORATS_RAW
    for _cm, m_fr, _m_ar in muns
]

MUNICIPALITES_DETAILS: List[Dict[str, str]] = [
    {
        "code_municipalite": cm,
        "nom_fr": m_fr,
        "nom_ar": m_ar,
        "code_gouvernorat": cg,
        "gouvernorat_fr": g_fr,
        "gouvernorat_ar": g_ar,
    }
    for cg, g_fr, g_ar, muns in _GOUVERNORATS_RAW
    for cm, m_fr, m_ar in muns
]

_MUN_LOOKUP: Dict[str, Dict[str, str]] = {}
for _d in MUNICIPALITES_DETAILS:
    _MUN_LOOKUP[_d["nom_fr"].strip().lower()] = _d
    _MUN_LOOKUP[_d["nom_ar"].strip().lower()] = _d
    _MUN_LOOKUP[_d["code_municipalite"].strip()] = _d
# Alias courants (anciens libellés)
for _alias, _target in (
    ("tunis", "tunis ville"),
    ("le kram", "el kram"),
    ("radès", "rades"),
    ("hammam-lif", "hammam lif"),
    ("mégrine", "megrine"),
    ("ezzahra", "ez-zahra"),
    ("manouba", "mannouba"),
    ("kélibia", "kelibia"),
    ("ras jebel", "ras el djebel"),
    ("medjez el-bab", "medjez el bab"),
    ("msaken", "m'saken"),
    ("kalaa kebira", "kalâa kébira"),
    ("jemmal", "djammel"),
    ("thyna", "tina"),
    ("djerba houmt souk", "djerba houmet souk"),
    ("ben gardane", "ben guerdane"),
    ("métlaoui", "metlaoui"),
):
    if _target in _MUN_LOOKUP and _alias not in _MUN_LOOKUP:
        _MUN_LOOKUP[_alias] = _MUN_LOOKUP[_target]


def lookup_municipalite_info(nom_ou_code: str) -> Dict[str, str]:
    """Retourne {'code_municipalite', 'gouvernorat', 'code_gouvernorat', 'nom_fr', 'nom_ar'} pour une commune."""
    key = (nom_ou_code or "").strip().lower()
    info = _MUN_LOOKUP.get(key)
    if info:
        return {
            "code_municipalite": info["code_municipalite"],
            "gouvernorat": info["gouvernorat_fr"],
            "code_gouvernorat": info["code_gouvernorat"],
            "nom_fr": info["nom_fr"],
            "nom_ar": info["nom_ar"],
        }
    return {
        "code_municipalite": "",
        "gouvernorat": "",
        "code_gouvernorat": "",
        "nom_fr": (nom_ou_code or "").strip(),
        "nom_ar": "",
    }


def configure_gouvernorat_municipalite_combos(combo_gouv, combo_mun) -> None:
    """Configure un couple de QComboBox (Gouvernorat -> Municipalité) avec filtrage dynamique et auto-complétion."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QCompleter

    combo_gouv.blockSignals(True)
    combo_gouv.clear()
    combo_gouv.addItem("Tous les gouvernorats", "")
    for g_fr in GOUVERNORATS_TUNISIE:
        nb = len(MUNICIPALITES_PAR_GOUVERNORAT[g_fr])
        combo_gouv.addItem(f"{g_fr} ({nb})", g_fr)
    combo_gouv.setCurrentIndex(0)
    combo_gouv.blockSignals(False)

    combo_mun.setEditable(True)
    combo_mun.setInsertPolicy(combo_mun.InsertPolicy.NoInsert)

    def _refresh_mun(_idx: int = 0) -> None:
        gouv = str(combo_gouv.currentData() or "")
        items = MUNICIPALITES_PAR_GOUVERNORAT.get(gouv, MUNICIPALITES_TUNISIE) if gouv else MUNICIPALITES_TUNISIE
        combo_mun.blockSignals(True)
        combo_mun.clear()
        combo_mun.addItems(items)
        combo_mun.setCurrentText("")
        comp = QCompleter(items, combo_mun)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        combo_mun.setCompleter(comp)
        combo_mun.blockSignals(False)

    combo_gouv.currentIndexChanged.connect(_refresh_mun)
    _refresh_mun()
    le = combo_mun.lineEdit()
    if le is not None:
        le.setPlaceholderText("Choisir ou saisir une municipalité...")


# =============================================================================
#  CALCUL & PARSING UNIFIÉ DE LA RÉPARTITION TCL (CA & SUPERFICIE)
# =============================================================================

def _normalize_etablissements(rows: List[Dict[str, Any]]) -> None:
    """Normalise est_principal et code_etablissement ('0' pour le principal, '1', '2'... pour les secondaires)."""
    if not rows:
        return
    principal_idx = next((i for i, r in enumerate(rows) if bool(r.get("est_principal"))), -1)
    if principal_idx < 0:
        principal_idx = 0
    sec_num = 1
    for i, r in enumerate(rows):
        is_p = (i == principal_idx)
        r["est_principal"] = is_p
        if is_p:
            r["code_etablissement"] = "0"
        else:
            r["code_etablissement"] = str(sec_num)
            sec_num += 1


def parse_tcl_repartition_json(raw_json: Any) -> Tuple[str, List[Dict[str, Any]]]:
    """Parse un JSON de répartition TCL (format historique list ou nouveau dict {methode, rows}).

    Retourne (methode, rows) où methode ∈ {'ca', 'superficie'}.
    """
    import json

    if not raw_json:
        return "ca", []
    try:
        parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except Exception:
        return "ca", []

    methode = "ca"
    raw_rows = []
    if isinstance(parsed, dict):
        m = str(parsed.get("methode", "ca") or "ca").strip().lower()
        methode = "superficie" if m in ("superficie", "surface", "m2") else "ca"
        if isinstance(parsed.get("rows"), list):
            raw_rows = parsed["rows"]
    elif isinstance(parsed, list):
        raw_rows = parsed

    rows: List[Dict[str, Any]] = []
    for rd in raw_rows:
        if not isinstance(rd, dict):
            continue
        mun = str(rd.get("municipalite", "") or "").strip()
        ca_loc = float(rd.get("ca_local", 0.0) or 0.0)
        ca_exp = float(rd.get("ca_export", 0.0) or 0.0)
        ca_tot = float(rd.get("ca", 0.0) or 0.0)
        if ca_loc <= 0.0 and ca_exp <= 0.0 and ca_tot > 0.0:
            ca_loc = ca_tot
        elif ca_tot <= 0.0 and (ca_loc > 0.0 or ca_exp > 0.0):
            ca_tot = round(ca_loc + ca_exp, 3)
        surf = float(rd.get("superficie", 0.0) or 0.0)
        pct = float(rd.get("pourcentage", 0.0) or 0.0)
        part = float(rd.get("part_tcl", 0.0) or 0.0)
        if mun or ca_tot > 0.0 or surf > 0.0 or pct > 0.0:
            info = lookup_municipalite_info(mun)
            code_mun = str(rd.get("code_municipalite", "") or "").strip() or info["code_municipalite"]
            gouv = str(rd.get("gouvernorat", "") or "").strip() or info["gouvernorat"]
            rows.append({
                "code_municipalite": code_mun,
                "gouvernorat": gouv,
                "municipalite": mun,
                "est_principal": bool(rd.get("est_principal", False)),
                "code_etablissement": str(rd.get("code_etablissement", "") or "").strip(),
                "ca_local": round(max(0.0, ca_loc), 3),
                "ca_export": round(max(0.0, ca_exp), 3),
                "ca": round(max(0.0, ca_tot), 3),
                "superficie": round(max(0.0, surf), 2),
                "pourcentage": round(max(0.0, pct), 4),
                "part_tcl": round(max(0.0, part), 3),
            })
    _normalize_etablissements(rows)
    return methode, rows


def compute_tcl_repartition(
    methode: str,
    rows: List[Dict[str, Any]],
    ca_local_total: float,
    ca_export_total: float,
    tcl_minimum: float,
) -> Dict[str, Any]:
    """Calcule la répartition exacte de la TCL entre municipalités (Art. 37 & 38 CFL).

    - Mode 'superficie' (Section 1 Page 11) : prorata de la superficie couverte (m²).
    - Mode 'ca' (Section 2 Page 11) :
      * Pondération exacte 0,2 % sur CA local + 0,1 % sur CA export (et prorata si minimum TCL).
      * Si le CA réparti est partiel (< CA total déclaré), divise par le CA / poids total déclaré
        (ne sur-attribue pas 100 % de la TCL à une répartition incomplète).
      * Si la répartition est équilibrée (écart <= 0,005 D), ajuste l'arrondi au millime sur la
        dernière ligne positive afin que Σ part_tcl == tcl_a_repartir exactement.
    """
    m = "superficie" if (methode or "ca").strip().lower() in ("superficie", "surface", "m2") else "ca"
    ca_loc_tot = round(max(0.0, float(ca_local_total or 0.0)), 3)
    ca_exp_tot = round(max(0.0, float(ca_export_total or 0.0)), 3)
    ca_tcl_total = round(ca_loc_tot + ca_exp_tot, 3)
    due = round(ca_loc_tot * 0.002 + ca_exp_tot * 0.001, 3)
    tcl_a_repartir = round(max(due, max(0.0, float(tcl_minimum or 0.0))), 3)

    out_rows: List[Dict[str, Any]] = []

    if m == "superficie":
        total_surf = round(sum(max(0.0, float(r.get("superficie", 0.0) or 0.0)) for r in rows), 2)
        last_pos = max((i for i, r in enumerate(rows) if float(r.get("superficie", 0.0) or 0.0) > 0), default=-1)
        cum_part = 0.0
        for i, r in enumerate(rows):
            surf = round(max(0.0, float(r.get("superficie", 0.0) or 0.0)), 2)
            if total_surf > 0.0 and surf > 0.0:
                pct = round((surf / total_surf) * 100.0, 2)
                if i == last_pos:
                    part = round(max(0.0, tcl_a_repartir - cum_part), 3)
                else:
                    part = round(tcl_a_repartir * (surf / total_surf), 3)
                    cum_part = round(cum_part + part, 3)
            else:
                pct = 0.0
                part = 0.0
            mun_s = str(r.get("municipalite", "") or "").strip()
            info_s = lookup_municipalite_info(mun_s)
            out_rows.append({
                "code_municipalite": str(r.get("code_municipalite", "") or "").strip() or info_s["code_municipalite"],
                "gouvernorat": str(r.get("gouvernorat", "") or "").strip() or info_s["gouvernorat"],
                "municipalite": mun_s,
                "est_principal": bool(r.get("est_principal", False)),
                "code_etablissement": str(r.get("code_etablissement", "") or "").strip(),
                "superficie": surf,
                "ca_local": 0.0,
                "ca_export": 0.0,
                "ca": 0.0,
                "pourcentage": pct,
                "part_tcl": part,
            })
        _normalize_etablissements(out_rows)
        tot_part = round(sum(float(x["part_tcl"]) for x in out_rows), 3)
        return {
            "methode": "superficie",
            "tcl_a_repartir": tcl_a_repartir,
            "ca_tcl_total": ca_tcl_total,
            "total_base_repartie": total_surf,
            "total_part_tcl": tot_part,
            "tcl_non_repartie": round(max(0.0, tcl_a_repartir - tot_part), 3),
            "is_balanced": total_surf > 0.0,
            "rows": out_rows,
        }

    # Mode CA (Section 2) : distinction exacte CA local (0,2 %) vs CA export (0,1 %)
    weights: List[float] = []
    cas: List[Tuple[float, float, float]] = []
    for r in rows:
        cl = round(max(0.0, float(r.get("ca_local", 0.0) or 0.0)), 3)
        ce = round(max(0.0, float(r.get("ca_export", 0.0) or 0.0)), 3)
        ct = round(max(0.0, float(r.get("ca", 0.0) or 0.0)), 3)
        if cl <= 0.0 and ce <= 0.0 and ct > 0.0:
            cl = ct
        else:
            ct = round(cl + ce, 3)
        cas.append((cl, ce, ct))
        weights.append(cl * 0.002 + ce * 0.001)

    total_ca_rep = round(sum(ct for _, _, ct in cas), 3)
    w_sum = sum(weights)
    w_declared = ca_loc_tot * 0.002 + ca_exp_tot * 0.001

    is_partial = (ca_tcl_total > 0.0) and (total_ca_rep < ca_tcl_total - 0.005)
    is_balanced = (ca_tcl_total > 0.0) and (abs(total_ca_rep - ca_tcl_total) <= 0.005)
    denom_w = w_declared if (is_partial and w_declared > 0.0) else w_sum
    denom_ca = ca_tcl_total if is_partial else total_ca_rep

    last_pos = max((i for i, w in enumerate(weights) if w > 0.0), default=-1)
    cum_part = 0.0

    for i, r in enumerate(rows):
        cl, ce, ct = cas[i]
        w = weights[i]
        if denom_w > 0.0 and w > 0.0:
            pct = round((ct / denom_ca) * 100.0, 2) if denom_ca > 0.0 else round((w / denom_w) * 100.0, 2)
            if (not is_partial) and i == last_pos:
                part = round(max(0.0, tcl_a_repartir - cum_part), 3)
            else:
                part = round(tcl_a_repartir * (w / denom_w), 3)
                cum_part = round(cum_part + part, 3)
        else:
            pct = 0.0
            part = 0.0
        mun_c = str(r.get("municipalite", "") or "").strip()
        info_c = lookup_municipalite_info(mun_c)
        out_rows.append({
            "code_municipalite": str(r.get("code_municipalite", "") or "").strip() or info_c["code_municipalite"],
            "gouvernorat": str(r.get("gouvernorat", "") or "").strip() or info_c["gouvernorat"],
            "municipalite": mun_c,
            "est_principal": bool(r.get("est_principal", False)),
            "code_etablissement": str(r.get("code_etablissement", "") or "").strip(),
            "ca_local": cl,
            "ca_export": ce,
            "ca": ct,
            "superficie": 0.0,
            "pourcentage": pct,
            "part_tcl": part,
        })

    _normalize_etablissements(out_rows)
    tot_part = round(sum(float(x["part_tcl"]) for x in out_rows), 3)
    return {
        "methode": "ca",
        "tcl_a_repartir": tcl_a_repartir,
        "ca_tcl_total": ca_tcl_total,
        "total_base_repartie": total_ca_rep,
        "total_part_tcl": tot_part,
        "tcl_non_repartie": round(max(0.0, tcl_a_repartir - tot_part), 3),
        "is_balanced": is_balanced,
        "rows": out_rows,
    }
