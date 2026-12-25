# FDE proses xəritəsi: iş prosesindən pilot həllə

FDE (Forward Deployed Engineer) koda müştərinin işini müşahidə etməklə başlayır: iş indi necə görülür, vaxt harada itir, ən kiçik hansı həll bunu düzəldir. Bu layihədə müştəri iş axtaran adamdır, yəni mən özüm.

## 1. Müştəri və problem

Vakansiyalara work.az, jobsearch.az, hellojob.az və digər saytlarda baxıram. Ən çox vaxt müraciətə yox, **seçimə** gedir. Hər dəfə üç suala cavab axtarıram:

1. Bu gün mənə ən uyğun 5 vakansiya hansıdır?
2. Bu vakansiyanın tələblərindən hansını bilirəm, hansını bilmirəm?
3. Ən çox istənilən, amma məndə olmayan bacarıq hansıdır?

## 2. İndiki proses

```mermaid
flowchart TD
    A[Bir neçə saytı aç] --> B[Elanı tap və oxu]
    B --> C{Mənə uyğundur?}
    C -->|Əmin deyiləm| D[Tələbləri CV ilə gözlə tutuşdur]
    D --> C
    C -->|Yox| B
    C -->|Hə| E[CV göndər]
    E --> F[Cavabı yadda saxlamağa çalış]
    classDef pain fill:#ffe1d8,stroke:#c23a16,color:#3d1206
    class B,C,D,F pain
```

Qırmızı addımlar vaxt aparan və ya səhv yaranan yerlərdir:

| Addım | Problem |
|---|---|
| Elanı oxumaq | Eyni elan bir neçə saytda təkrar çıxır |
| Uyğunluğu yoxlamaq | Qərar hisslə verilir, hər dəfə fərqli ola bilər |
| CV ilə tutuşdurmaq | Çatmayan bacarıqlar heç yerdə yığılmır, nəyi öyrənmək lazım olduğu görünmür |
| Cavabı izləmək | Hansı şirkətə nə vaxt yazıldığı unudulur |

Daha bir gizli itki var. Junior və intern iş axtardığım üçün senior elanlarını oxumadan keçirdim. Halbuki sahənin hansı bacarıqları istədiyi ən çox orada yazılır. Nəticədə nəyi bilmədiyimi də bilmirdim.

**Ölçü (öz təxminim, saniyəölçənlə yox):**

- Bir baxışda sahəmə aid 6-7 yeni elan olur, hər gün yeni elan çıxmır.
- Bir elan üzrə əsaslı qərar 20-30 dəqiqə çəkirdi, çünki CV-ni yanıma qoymurdum, tələbləri yaddaşla yoxlayırdım.
- Bəzən 5 dəqiqə baxıb, uyğun olub-olmadığını bilmədən keçirdim.
- Müraciət sayı sabit deyil: uyğun elan tapılanda edirəm, tapılmayanda etmirəm.

## 3. Pilotun sərhədi

Darboğaz seçimdir, ona görə pilot əvvəl onu həll edir. Qalan hissələr bu nüvənin üstünə əlavə olunub.

| Pilotda var | Pilotda yoxdur, səbəbi |
|---|---|
| Mətn və ya linklə elan əlavə etmək, jobsearch.az-dan avtomatik yığım | Bütün saytlardan yığım: bəzi saytların qaydaları bota icazə vermir |
| 0-100 uyğunluq balı, çatmayan bacarıqlar | Avtomatik müraciət göndərmək: son qərar insanda qalmalıdır |
| Müsahibə sualları, uyğun CV, məktub | Bir neçə istifadəçi: pilot bir nəfər üçündür |
| Telegram xəbərdarlığı, müraciət izləyicisi | Serverdə yerləşdirmə: hazırda öz kompüterimdə işləyir |

## 4. Yeni proses

```mermaid
flowchart TD
    A[İnsan: linki və ya mətni əlavə edir] --> B[Gemini: şirkət, bacarıq, maaşı ayırır]
    N[Kod: jobsearch.az-da yeni elan tapır] --> B
    B --> C{Kod: bazada var?}
    C -->|Hə| D[Təkrar yazılmır]
    C -->|Yox| E[Gemini: şübhəli əlamətləri axtarır]
    E --> F[Kod: 0-100 bal hesablayır]
    F --> G{Bal 70 və yuxarı?}
    G -->|Hə| H[n8n: Telegram-a xəbər göndərir]
    G -->|Yox| I[Paneldə qalır, çatmayan bacarıqlar sayılır]
    H --> J[İnsan: oxuyur və qərar verir]
    J --> K[İnsan: müraciət edir]
    K --> L[n8n: 7 gün cavab yoxdursa xatırladır]
    I --> M[Gemini: həftəlik öyrənmə planı yazır]
    classDef human fill:#fff1b8,stroke:#a57a00,color:#2b2000
    classDef ai fill:#cfe6ff,stroke:#2a66a8,color:#0a2440
    classDef code fill:#bdeedb,stroke:#007a5e,color:#06211c
    class A,J,K human
    class B,E,M ai
    class C,D,F,G,H,I,L code
```

Sarı: insan. Mavi: Gemini. Yaşıl: kod və n8n.

**İş bölgüsünün qaydası:** Gemini mətni başa düşür, kod hesablayır və yoxlayır, qərarı insan verir. Ona görə balı Gemini-dən soruşmuruq: eyni bacarıq siyahılarına düstur həmişə eyni balı verir və onu izah etmək olur.

## 5. Risklər və qarşısı

| Risk | Nə edilib |
|---|---|
| Gemini bacarıq uydurur | Kod yalnız elanda olan bacarıqları qəbul edir |
| CV-yə olmayan bacarıq düşür | Hazır CV yoxlanır, tapılsa verilmir. İl və rəqəmləri insan yoxlamalıdır |
| Gemini təhlükəli SQL yazır | Sorğu yoxlanır, baza istifadəçisi yalnız oxuya bilir |
| Saxta vakansiya | Şübhə əlamətləri elandan sitatla göstərilir. `normal` nəticəsi zəmanət deyil |
| Şəxsi məlumat sızır | Hər kəs yalnız öz hesabını görür, parolun yalnız izi (hash) saxlanır. Açarlar `.env`-dədir, GitHub-a düşmür. CV mətni emal üçün Gemini API-yə göndərilir |
| Gemini cavab vermir | Təkrar cəhd edilir, sonra aydın xəta göstərilir |

## 6. Pilot uğurlu sayılır, əgər

| Meyar | Necə ölçülür |
|---|---|
| Bir elan üçün qərar daha tez verilir | Əvvəlki və indiki dəqiqələr müqayisə olunur |
| Bal mənim qərarıma uyğun gəlir | 10 elanı əvvəl özüm sıralayıram, sonra sistemin ilk 5-i ilə tutuşdururam |
| Ayrılan məlumat düzgündür | 10 elanda şirkət və bacarıqlar əllə yoxlanır |
| Müraciət unudulmur | 7 gün cavabsız qalan hər müraciət üçün xatırlatma gəlir |

**İlk nəticə (öz təxminim):**

| | Əvvəl | Radarla |
|---|---|---|
| Bir elan üzrə qərar | 20-30 dəqiqə | ən çox 5 dəqiqə |
| 6-7 elan üçün cəmi (hesablanıb) | 2-3,5 saat | ən çox 35 dəqiqə |
| Bilmədiyim bacarıqlar | yadda qalmırdı | siyahıda və qrafikdə görünür |

Dəyişən təkcə vaxt deyil: əvvəl uyğun olub-olmadığımı təxmin edirdim, indi nəyi bildiyimi və nəyi öyrənməli olduğumu görürəm.

Balın mənim sıralamamla uyğunluğu hələ ölçülməyib.

## 7. Növbəti addım

Əvvəl 6-cı bölmədəki sıralama tutuşdurması aparılır. Sonra serverdə yerləşdirmə və səsli müsahibə məşqi. Bal qərarımla uyğun gəlməsə, əvvəl düsturdakı çəkilər (70/30) dəyişdirilir.
