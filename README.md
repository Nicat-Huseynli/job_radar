# İş Radarı

Vakansiyanı oxuyan, sənə nə qədər uyğun olduğunu 0-100 balla göstərən, çatmayan bacarıqları tapan və müsahibəyə hazırlayan AI köməkçisi.

LTC Lab AI Engineer kursunun 2-ci ay layihəsi. Problemin necə seçildiyi və pilotun ölçüləri: [FDE proses xəritəsi](docs/proses-xeritesi.md).

![Veb panel, uydurma sınaq məlumatı ilə](docs/panel.png)

## Üç suala cavab verir

1. Bu gün mənə ən uyğun 5 vakansiya hansıdır?
2. Bu vakansiyanın tələblərindən hansını bilirəm, hansını bilmirəm?
3. Ən çox istənilən, amma məndə olmayan bacarıq hansıdır?

## Nə edir

- **Hesablar:** hər kəs öz hesabını açıb öz CV-sini yükləyir. CV, bal, sənədlər, plan və müraciətlər yalnız sahibinə görünür, vakansiyalar hamı üçün ortaqdır.
- **Vakansiya əlavəsi:** link və ya mətn verirsən, Gemini şirkəti, bacarıqları və maaşı ayırır. Eyni elan ikinci dəfə yazılmır.
- **CV-yə görə internetdə axtarış:** CV-dəki bacarıqlardan sənə uyğun vəzifələri tapır (məsələn, Python Developer, Data Analyst) və jobsearch.az, edumap.az, smartjob.az saytlarında onların elanlarını axtarır. Siyahıda hazırda saytda olan uyğun elanlar görünür. Oxunan elan bazada saxlanır ki, ikinci dəfə Gemini-yə göndərilməsin. İstəmədiyin vəzifəni siyahıdan çıxara bilərsən. İşə salmaq: "İnternetdə axtar" düyməsi ilə və ya n8n ilə gündə 2 dəfə.
- **Uyğunluq balı:** CV ilə müqayisə, bildiyin və çatmayan bacarıqlar.
- **Səviyyə, təcrübə, yaş:** elan intern, junior, middle və ya senior kimi ayrılır, paneldə süzülür. Tələb olunan il və yaş da göstərilir. CV-dən sənin səviyyən tapılır (əllə dəyişmək olur), elanınkı fərqlidirsə, xəbərdarlıq çıxır. Doğum ilini yazsan, yaş tələbi uyğun gəlməyəndə xəbərdarlıq çıxır, bal dəyişmir. Səviyyən senior deyilsə, senior elanı Telegram-a göndərilmir, amma bacarıqları öyrənmə planında sayılır.
- **Hazırlıq:** müsahibə sualları (bal 70 və yuxarı olanda), vakansiyanın dilində CV və motivasiya məktubu.
- **Sual-cavab:** statistika sualları SQL-ə, məzmun sualları RAG-a gedir. Təkrar sual Redis-dən cavablanır.
- **Şübhəli vakansiya işarəsi:** əlamətlər elandan sitatla göstərilir.
- **Telegram:** yüksək ballı yeni vakansiya və 7 gün cavabsız qalan müraciət barədə xəbər (n8n).
- **Öyrənmə planı:** çatmayan bacarıqlar üçün həftəlik tapşırıqlar. Hər tapşırığın altında öyrənmə linkləri və qeyd yeri var, üstünə basanda Gemini-nin yazdığı dərs açılır.
- **Planın köməkçisi:** tapşırıq üzrə 3 sualla səni yoxlayır, vaxtına görə nədən başlamağı deyir, öyrəndiyin bacarığı müsahibədə necə danışacağını yazır.
- **Öyrəndiyini CV-yə əlavə etmək:** həftə bitəndə CV üçün cümlə təklif olunur. Sən təsdiqləyəndən sonra əlavə olunur, uyğun vakansiyaların balı yenilənir.

## Quruluş

```mermaid
flowchart LR
    U[Veb panel] --> API[FastAPI]
    N[n8n] --> API
    N --> T[Telegram]
    API --> G[Gemini]
    API --> P[(PostgreSQL + pgvector)]
    API --> R[(Redis)]
```

**Balın düsturu** (`app/matcher.py`): `70 × bacarıq əhatəsi + 30 × mənaca yaxınlıq`. Bacarıqları Gemini tutuşdurur, nəticəni kod yoxlayır və balı kod hesablayır.

| Hissə | Fayl |
|---|---|
| Endpoint-lər | `app/main.py` |
| Giriş, parol, icazələr | `app/auth.py`, `app/protection.py` |
| Hər kəs yalnız öz məlumatını görür | `app/ownership.py` |
| Cədvəllər və API formaları | `app/models.py`, `app/schemas.py` |
| Linki oxumaq, mətndən məlumat ayırmaq | `app/page.py`, `app/extractor.py` |
| CV-yə uyğun vəzifələr, avtomatik yığım | `app/roles.py`, `app/collector.py` |
| Dublikat filtri, embedding | `app/dedupe.py`, `app/embeddings.py` |
| CV və RAG | `app/cv.py`, `app/rag.py` |
| Bal, bacarıq adları | `app/matcher.py`, `app/skills.py` |
| Səviyyə və yaş xəbərdarlığı | `app/level.py`, `app/age.py` |
| Router, yalnız oxuyan SQL, cache | `app/router.py`, `app/db_readonly.py`, `app/cache.py` |
| Müsahibə, CV və məktub | `app/interview.py`, `app/documents.py` |
| Şübhə yoxlaması, müraciətlər, xəbərdarlıq | `app/suspicion.py`, `app/applications.py`, `app/alerts.py` |
| Öyrənmə planı, dərs, linklər | `app/learning.py`, `app/lesson.py`, `app/links.py` |
| Planın köməkçisi | `app/coach.py` |
| Öyrənilən bacarıqlar | `app/learned.py` |
| Veb panel | `app/static/` |

## İşə salmaq

Lazımdır: Docker Desktop və [Gemini API açarı](https://aistudio.google.com/apikey).

1. `.env.example` faylının surətini `.env` adı ilə saxla, parolları və `GOOGLE_API_KEY`-i yaz.
2. `docker compose up -d --build`
3. Paneli aç: http://localhost:8000 (API sənədi: http://localhost:8000/docs)
4. "Hesabım yoxdur, yaratmaq istəyirəm" düyməsi ilə qeydiyyatdan keç. **İlk hesab layihə sahibinin olur:** avtomatik yığım və Telegram onunla işləyir, login-dən əvvəl yığılmış məlumat da ona keçir.
5. "Əlavə et" bölməsində CV-ni (PDF) yüklə, sonra vakansiya əlavə et.

**n8n üçün açar:** n8n parolla yox, ayrıca açarla girir.

1. Açar yarat: `docker compose exec api python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. Onu `.env`-də `N8N_TOKEN=` sətrinə yaz və `docker compose up -d` işlət.
3. n8n-də "Header Auth" credential yarat: Name `X-Radar-Token`, Value həmin açar. Onu bütün HTTP Request node-larında seç.

Bu açarla yalnız yığım, qiymətləndirmə və xəbərdarlıqlar işləyir, CV və müraciətlərin siyahısı açılmır.

**Telegram (istəyə bağlı):** n8n-də `n8n/telegram-xeberdarliq.json` faylını import et, Telegram node-unda bot tokenini credential kimi əlavə et və `CHAT_ID_BURA` yerinə öz chat ID-ni yaz. Bunu yalnız n8n-in içində et, fayla yazma. n8n Docker-də deyilsə, `host.docker.internal` yerinə `localhost` yaz.

**Avtomatik yığım (istəyə bağlı):** `n8n/vakansiya-yigimi.json` faylını import edib aktivləşdir. n8n CV-si olan bütün istifadəçilərin vəzifələrini birlikdə axtarır.

**Parol unudulub:** `docker compose exec api python -m app.reset_password istifadeci_adi`

## Təhlükəsizlik

- API açarları və baza parolları yalnız `.env`-dədir, GitHub-a düşmür.
- İstifadəçinin parolu heç yerdə açıq saxlanmır: bazada yalnız Argon2 izi (hash) olur. Loga və xəta mesajına yazılmır.
- Giriş açarı HttpOnly cookie-dədir (JavaScript oxuya bilmir), 14 gün işləyir, bazada yalnız izi saxlanır. Parol dəyişəndə bütün girişlər bağlanır.
- 5 səhv paroldan sonra həmin ad 15 dəqiqə bağlanır.
- Yeni yazılan endpoint də daxil olmaqla hər şey giriş tələb edir. Girişsiz açılanlar `app/auth.py`-dəki `PUBLIC_PATHS` siyahısındadır.
- Şəxsi cədvəllərin sorğularına istifadəçi filtri avtomatik əlavə olunur. Sual-cavabdakı SQL də yalnız sual verənin ballarını və müraciətlərini görür, cache hər istifadəçi üçün ayrıdır.
- Gemini-nin yazdığı SQL əvvəl yoxlanır, sonra yalnız oxuya bilən `radar_ro` istifadəçisi ilə işləyir.
- Link oxunanda daxili ünvanlar bağlanır, saytın `robots.txt` faylına əməl olunur. İnternet axtarışı elan linklərini saytların sitemap faylından götürür, eyni saytın səhifələri arasında 3 saniyə gözləyir.
- Yaradılan CV-də çatmayan bacarıq adı görünsə, CV verilmir.

## Məhdudiyyətlər

- İnternetə çıxarmaq üçün HTTPS lazımdır (onda `.env`-də `COOKIE_SECURE=1`). HTTPS olmasa, parol şəbəkədə açıq gedir.
- Bütün hesablar eyni Gemini açarının limitindən istifadə edir, hesab başına limit yoxdur. Yeni qeydiyyatı bağlamaq üçün: `REGISTRATION_OPEN=0`.
- Telegram xəbərləri yalnız layihə sahibinə gedir.
- CV mətni bazada şifrələnmir: bazaya girişi olan adam (layihə sahibi) onu oxuya bilər.
- CV və vakansiya mətni emal üçün Gemini API-yə göndərilir.
- Yaradılan CV-də illəri, rəqəmləri və layihələri kod yoxlamır. Göndərməzdən əvvəl oxumaq lazımdır.
- `normal` nəticəsi vakansiyanın etibarlı olduğuna zəmanət vermir.
- Səviyyəni Gemini elandakı sözə və ya təcrübə ilinə görə seçir, səhv edə bilər. Elanda heç biri yazılmayıbsa, səviyyə boş qalır.
- Köməkçinin suallara verdiyi qiymət də Gemini-nindir, son nəticəni kod hesablayır.
- Öyrənilən bacarıq radarın CV-sinə yazılır, yüklədiyin PDF fayl dəyişmir.
- Dərsləri Gemini yazır, səhv ola bilər. Sənəd linklərinin açıldığını kod yoxlayır, YouTube üçün isə konkret video yox, axtarış linki verilir.
- İnternet axtarışı üç saytla işləyir. BirJob, work.az, hellojob.az və busy.az qaydalarında botla məlumat toplamağı qadağan edir, ona görə qoşulmayıb. Elanın uyğunluğu əvvəl linkdəki sözlərə görə seçilir, adı fərqli yazılan elan qaça bilər. Tələbləri yazılmayan və 30 gündür dəyişməyən elan götürülmür.
- Bacarıqlar CV-dən texniki söz kimi çıxarılır, ona görə bal hələlik IT üzrə CV-lərdə yaxşı işləyir.
- Bəzi saytlar linklə oxunmur, onda mətn əllə yapışdırılır.
