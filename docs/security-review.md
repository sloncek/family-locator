# Varnostna analiza in načrt popravkov

Datum: 13. december 2026. Pregledana osnova: `1f6c509391c7d58e194dc84af8554bfa444abf7d` (0.6.0).
Popravljena različica tega forka: **0.7.0**. To je pregled izvorne kode in avtomatiziranih
preizkusov, ne certifikat ali penetracijski test žive namestitve.

## Odločitev

Različica 0.6.0 potrebuje popravke pred uporabo z občutljivimi družinskimi lokacijami.
Ta sprememba odpravlja spodaj navedene programske napake in uvaja strožje privzete
nastavitve. Primerna je za preizkus na ločeni namestitvi Home Assistanta; resnična
OwnTracks/Apple prijava in delovanje na telefonih še zahtevata sprejemni preizkus.
Sistem predpostavlja zaupanja vrednega administratorja in varno, posodobljeno namestitev HA.

## Sestava in pretok podatkov

- `__init__.py`: življenjski cikel integracije, statične datoteke in upravne storitve.
- `config_flow.py`: začetna konfiguracija, HTTPS in nastavitve hrambe/zasebnosti.
- `hub.py`: člani, povabila, OwnTracks webhooki, zadnje lokacije, sledenje v živo in poti domov.
- `crypto.py`: OwnTracks SecretBox (XSalsa20-Poly1305), naključni ključi.
- `access.py`, `websocket_api.py`: dovoljenja prijavljenih uporabnikov in API uporabniškega vmesnika.
- `db.py`: SQLite zbirka zgodovine z indeksnim ključem `(member, tst)` in časovnim čiščenjem.
- `findmy.py`, `findmy_service.py`: prijava Apple, 2FA, začasne in trajne seje ter periodično lociranje.
- `safety.py`, `driving.py`: hevristika nesreč, odgovori na opozorila in analiza vožnje.
- `frontend/family-locator.js`: zemljevid, zgodovina poti, upravljanje članov in dodatne poizvedbe.
- `device_tracker.py`, `sensor.py`, `binary_sensor.py`: podatki izpostavljeni samemu HA.
- `.github/workflows`: testi, preverjanje HACS in hassfest; zunanja izvršljiva koda v CI.

Telefon OwnTracks → HTTPS webhook → preverjanje šifriranja in vsebine → SQLite / HA entitete.
HA vrne šifrirane ukaze in dovoljene zadnje lokacije drugih članov. Find My poteka prek
Applove storitve, drugi sledilniki prek svojih integracij; zanje OwnTracks šifriranje ne velja.
Uporabniški vmesnik se prijavi z obstoječo HA sejo in uporablja HA WebSocket API.

Varovana sredstva so natančne lokacije, dom in navade družine, otroške poti, identiteta
članov, skrivni webhook naslovi, šifrirni ključi, Apple seje in dostop do preostalega HA.
Upoštevani napadalci: obiskovalec brez prijave, imetnik razkritega dela povabila, uporabnik
z omejenimi dovoljenji, kompromitiran telefon in imetnik kopije HA datotek.

## Ugotovitve in izvedena odprava

| ID | Ocena | Dokaz v osnovni različici | Popravek in pričakovano vedenje |
|---|---|---|---|
| FL-01 | Visoka, potreben skrivni naslov | `hub.py:_handle_location_hook`: pred prvo šifrirano zahtevo sprejme tudi prazno/nešifrirano zahtevo, porabi povabilo in vrne družinske lokacije. Stran povabila razkrije telefonski naslov brez fragmenta s ključem. | Vsaka zahteva mora dokazati poznavanje ključa; celoten paket se preveri pred spremembami. Napačne zahteve ne aktivirajo telefona, porabijo povabila ali izpraznijo ukazov. |
| FL-02 | Visoka za pričakovano zasebnost | `_reply()` razpošlje lokacije vseh članov ne glede na omejitve `access.py`. To je bilo opisano kot funkcija. | Telefon se mora enolično povezati z aktivnim HA uporabnikom. Prejme le lokacije, dovoljene temu uporabniku. Brez povezave ali pri več uporabnikih ne prejme drugih lokacij. |
| FL-03 | Srednja | Računi brez telefona dobijo privzeto vso zgodovino in live; stara migracija samodejno dodeli poln dostop. | Nove in nenastavljene prijave vidijo le sebe, lastno zgodovino in nimajo live. Samodejno dodeljevanje polnega dostopa je odstranjeno. Obstoječa izrecno shranjena dovoljenja ostanejo in jih mora admin pregledati. `user=None` ne pomeni admina. |
| FL-04 | Srednja | Ponovna izdaja povabila ne zamenja telefonskega naslova, če še ni povezan. Preklic odstrani povabilo, ne prej razkritih poverilnic. Iztek povabila ne prepreči poznejše prve povezave prek kopiranega naslova in ključa. | Ponovna izdaja vedno zamenja naslov in ključ. Preklic odprtega povabila zamenja poverilnice. Prva povezava zahteva nepretečeno povabilo. Strani imajo no-store, no-referrer, nosniff, prepoved okvirjev in omejen CSP. Gumb brez fragmenta ključa nima konfiguracijskega URL. |
| FL-05 | Srednja | Vhodni podatki dovolijo neveljavne koordinate, NaN/Infinity, čase daleč v prihodnosti in poljubne tipe nekaterih polj. | Skupna validacija vseh virov pred bazo in stranskimi učinki: končne številke, meje koordinat/telemetrije, čas znotraj hrambe in največ 5 minut v prihodnosti. Čiščenje pred obnovitvijo zadnjih lokacij odstrani tudi neveljavne stare koordinate in daljno prihodnost. |
| FL-06 | Srednja | Javni routing prejme domačo in trenutno lokacijo, frontend pa pošilja tudi točke poti s časovnimi oznakami. Izklopa ni. | Nova možnost `external_location_services`, privzeto false, prepreči integracijske poizvedbe za javne zemljevide, naslove in poti. Zemljevid ob izklopu kaže lokacije na prazni podlagi. Omogočanje je zavestna odločitev administratorja. |
| FL-07 | Srednja | `localStorage` trajno vsebuje izračunane poti in geografske naslove brez časovnega izteka. | Predpomnilnik ostane v pomnilniku trenutne strani. Ob nalaganju se izbrišejo stari ključi `fl.snap.*` in `fl.geo.*`. Sprememba uporabnika ali dovoljenj ponastavi ustrezni pomnilnik kartice. |
| FL-08 | Srednja | Začasne Apple seje ostanejo na disku ob neuspehu, izteku ali preklicu; časovna meja ni preverjena pri vseh korakih. Sočasne zahteve se prepletajo. | Brisanje začasnih map ob neuspehu, izteku, preklicu in odstranitvi člana; zagon počisti osirotele `pending_*` mape. Vsi nadaljevalni koraki preverijo 15-minutni rok. Ena zahteva na povabilo hkrati; omejitev ponovnih prijav in pošiljanja 2FA kod. |
| FL-09 | Srednja, potreben dostop do dogodkov HA | `safety.py` uporablja predvidljive akcije tipa `FAMILY_LOCATOR_OK_<member>`; potrditev ni vezana na primer. | Vsaka faza opozorila dobi naključni žeton; primerjava v stalnem času. Stare/ponarejene akcije se zavrnejo, neznana potrditev ne čisti obvestil. |
| FL-10 | Srednja, odvisna od obremenitve | Integracija nima svojih omejitev paketov, frekvence in ponovitve zajetega šifriranega zahtevka. | Omejitev na 256 KiB tudi pri chunked zahtevah, 1000 sporočil, 120 zahtev/minuto/člana. Find My 16 KiB. Omejen pomnilniški predpomnilnik 2048 šifriranih zahtev/člana zavrne ponovitve pred porabo ukazov. |
| FL-11 | Utrditev | SQLite dostopi so parametrizirani, datotečna dovoljenja pa sledijo privzetemu umasku. Odvisnosti imajo stare spodnje meje; CI uporablja premične reference. | Imenik baze 0700, baza 0600. Neposredni zahtevi sta `pynacl>=1.6.2` in `pyicloud>=2.6.4`, skladno z zahtevami HA za skupne knjižnice; testni različici sta pripeti. Pregledani ovoji GitHub Actions so pripeti na commit SHA, njihove notranje Docker slike pa ostajajo odvisnost ponudnika. |
| FL-12 | Napaka življenjskega cikla | Ob nalaganju se `fm_links` iz shrambe ne obnovi. | Odprta Find My povabila se po ponovnem zagonu obnovijo; test pokrije unload/setup. |

## Kaj je že bilo pravilno

Skrivnosti nastajajo prek `secrets`; SecretBox preverja avtentičnost šifriranih vsebin.
WebSocket upravni ukazi in upravne storitve preverjajo pravice na strežniku. Dostop do
zgodovine ima strežniška dovoljenja. SQLite uporablja parametrizirane poizvedbe. Lokalno
priložena knjižnica MapLibre prepreči izvajanje knjižnice iz CDN. Find My ne zapisuje gesla
v podatkovni model integracije, odstranjuje znana polja z geslom iz objekta knjižnice in
uporablja zasebne imenike. To ne zagotavlja izbrisa vseh kopij gesla iz pomnilnika Pythona
ali obnašanja vseh različic zunanjih knjižnic.

## Preostale omejitve in sprejete meje

1. **HA uporabniki niso medsebojno izolirani.** Dovoljenja integracije ščitijo njene API-je;
   HA entitete, recorder, drugi dashboardi, dogodki in druge integracije imajo svoj model
   dovoljenj. Dostopa do samega HA ne podeljuj nezaupanja vrednim osebam.
2. **Integracija teče v procesu HA.** Kompromitacija integracije ali njenih odvisnosti lahko
   vpliva na celoten HA, ne le na lokacije. Zunanji repozitorij HACS ni varnostni peskovnik.
3. **Podatki v mirovanju niso aplikacijsko šifrirani.** SQLite, HA shramba in varnostne kopije
   vsebujejo lokacije/ključe/seje. Potrebna sta zaščiten disk in varen dostop do kopij.
   Brisanje SQL zapisov ni zagotovljeno forenzično brisanje starih strani, WAL ali kopij.
4. **Apple seja je občutljiva poverilnica.** Izbira ene naprave v aplikaciji ni Applova omejitev
   pooblastil seje. Imetnik seje lahko dobi več dostopa, kot ga kaže aplikacija. Zlonamerni
   HA administrator lahko prestreže tudi geslo ob prijavi.
5. **Šifriranje ne prepreči lažnih koordinat kompromitiranega telefona.** To ni strojno
   potrjena GPS meritev in zaznavanje nesreč ni certificirana nujna služba.
6. **Predpomnilnik ponovitev je omejen in se ob restartu izgubi.** Enaki časi lokacij so še
   vedno deduplicirani v SQLite, ni pa trajnega kriptografskega zaporedja sporočil.
7. **Prej posredovanih podatkov ni mogoče odvzeti.** Sprememba dovoljenj prepreči prihodnje
   odgovore, ne izbriše lokacij, ki jih je telefon, uporabnik ali ponudnik že shranil.
8. **Privzeti izklop zunanjih storitev velja za to integracijo.** Apple/Google viri in druge
   HA integracije še vedno komunicirajo s svojimi ponudniki. Pri vklopu javnih storitev ti
   vidijo koordinate, območja, IP in pri ujemanju poti tudi časovne oznake.
9. **Fragment URL ni celovit mehanizem distribucije ključev.** Brskalnik ga ne pošlje pri
   zahtevi za stran, toda adminov API odgovor vsebuje celotno povabilo s ključem. Proxy,
   ki zaključuje TLS tega adminovega dostopa, lahko vidi tudi ta odgovor. Za ustvarjanje
   in deljenje povabil uporabljaj zaupanja vreden zasebni kanal; HA nadzoruje vse ključe.
10. **Varnostna obvestila imajo ločeno politiko prejemnikov.** Opozorila o nesrečah gredo odraslim članom in HA persistent notifications; lahko vsebujejo lokacijski URL. Omejitev pogleda zemljevida ni splošna omejitev teh obvestil. Pred uporabo preglej prejemnike in ne obravnavaj te integracije kot izolacije pred drugimi člani HA.
11. **Živa infrastruktura ni pregledana.** TLS, reverse proxy, dnevniki, HA različica,
    nastavitve gostitelja, dejanske seje in varnostne kopije niso bili dostopni temu pregledu.

## Odvisnosti in dokazila

`pip-audit` je za neposredni različici PyNaCl 1.6.2 in pyicloud 2.6.4 vrnil nič znanih
ranljivosti. Ločena sveža razrešitev 27 paketov neposrednih/prehodnih odvisnosti na Python
3.13 je prav tako vrnila nič; posnetek je v `security-dependency-audit.json`. To ni dokaz,
da so paketi brez napak ali da bo HA izbral enake prehodne različice.

Širši pregled začetnega testnega okolja (Python 3.13, HA 2026.2.3) je vrnil **207 opozoril
v 11 paketih**, med njimi HA, aiohttp, cryptography, Pillow in PyJWT. To je rezultat tega
lokalnega okolja, ne pregled uporabnikove namestitve in ne 207 novih napak te integracije.
Preverjeno novejše testno okolje (Python 3.14, HA 2026.10.4) je vrnilo še **45 opozoril v dveh paketih** (orjson 3.11.9 in Pillow 12.3.0). Tudi ta rezultat ni pregled uporabnikove namestitve.

Nadgradnja same integracije teh paketov v HA ne odpravi; potreben je posodobljen HA z
njegovimi usklajenimi odvisnostmi. Ne prepisuj HA pripetih odvisnosti ročno.

## Statični skenerji

Bandit je našel tri srednje ocene B608 pri sestavljanju SELECT stavkov: ročni pregled je potrdil, da se sestavlja le konstantni seznam stolpcev `FIELDS`, vsi uporabniški parametri pa ostanejo vezani prek `?`. To niso potrjene SQL-injekcije. Tri nizke ocene so dva namerna rezervna `except: pass` pri opcijskem cloud dostopu in nastavitev gesla na prazen niz po prijavi. Pregled delovne kopije z detect-secrets (brez generiranih cache datotek in minificirane knjižnice) ni našel poverilnic. To ni pregled vseh zgodovinskih Git objektov.

## Rezultati preverjanja popravka

- Python 3.13 / Home Assistant 2026.2.3: **91 uspešnih testov**.
- Python 3.14 / Home Assistant 2026.10.4: **91 uspešnih testov**.
- Node testni VM nad dejansko kodo kartice: **5 uspešnih testov** (brez dejanskega WebGL brskalnika).
- `node --check`, parsanje Python modulov in `git diff --check`: uspešno.
- Osnova pred popravki: 50 uspešnih testov in en neuspešen test zaradi manjkajočega ustvarjanja šifrirnega ključa v testni pripravi. Popravek ohrani preverjanje šifriranega odgovora in posodobi teste namenoma spremenjenih dovoljenj.
- Živi OwnTracks na telefonih, Apple 2FA in WebGL izris ostajajo ročni sprejemni preizkusi.

## Načrt izvedbe in sprejema

| Korak | Izvedba | Merilo sprejema |
|---|---|---|
| 1. Potrditev osnovnega stanja | Pregled vseh Python modulov, frontenda, dokumentacije, delovnih tokov in testov. | Jasna ločitev potrjenih napak, funkcij z vplivom na zasebnost in infrastrukturnih omejitev. |
| 2. Najprej zaščita podatkov | FL-01 do FL-05, FL-09 in FL-10. | Napačna zahteva nima stranskih učinkov; iztek/preklic delujeta; API in telefon spoštujeta dovoljenja. |
| 3. Zasebnost in življenjski cikel | FL-06 do FL-08, FL-11 in FL-12. | Brez javnih koordinatnih zahtev privzeto; brez trajnega browser cache; začasne seje se brišejo. |
| 4. Avtomatizirana regresija | Obstoječi testi plus `test_security.py` in `frontend-security.test.cjs`. | Python testi, Node testi, sintaksa in `git diff --check` uspešni. |
| 5. Pregledljiva objava | Commit v veji `security/location-privacy-hardening`, push v `sloncek/family-locator`, PR proti glavnemu delu istega forka. | Spremembe, dokumentacija, migracija in rezultati preverjanja so na GitHubu. Brez objave v upstream. |
| 6. Sprejem na ločenem HA | Nova povezava OwnTracks na iOS in Android, zagon iz ozadja, offline paket, omejen član, odvzem pravic, Find My s pravo 2FA in ponovni zagon. | Merjene lokacije delujejo; zavrnitve ne izpraznijo ukazov; seje se obnovijo/izbrišejo. Ta pregled tega fizičnega preizkusa ne nadomešča. |
| 7. Namestitev doma | Varnostna kopija, pregled migracije, posodobljen HA, nato namestitev in spremljanje. | Ni neželenih razkritij v proxy dnevnikih/kopijah; družina potrdi želeno deljenje lokacij. |

Navodila za nadgradnjo in povrnitev so v [security-upgrade.md](security-upgrade.md).
