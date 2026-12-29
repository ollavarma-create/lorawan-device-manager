# LoRaWAN Device Manager

[English](README.md) · Suomi

Ensimmäinen toteutussuunnitelma ESP32-pohjaisten LoRaWAN-laitteiden käyttöönottoon ja ylläpitoon ChirpStack v4:ssä. Ensimmäinen kohde on salaoja-anturin pöytäprototyyppi, jolla todennetaan koko ketju USB-asennuksesta OTA-päivitykseen.

## Laiteluettelo ja suunnittelu

Asenna tai päivitä käyttöliittymä repositorion juuressa komennolla `.venv/bin/python -m pip install -e 'app[gui]'`. Käynnistä `.venv/bin/lorawan-manager-gui`.

- Avaa **Devices → ChirpStack connections…**. Valitse osoite, tenant ja TLS ennen avaimen syöttämistä. **Refresh inventory** hakee sovellukset, profiilit ja laitteet. Toista kullekin palvelimelle tai tenantille. Puunäkymä näyttää jokaisesta yhteydestä viimeisen onnistuneen haun ajan ja tiedot seuraavaan päivitykseen asti.
- **Manager tag** tarkoittaa, että ChirpStackissa on merkintä `managed_by=lorawan-device-manager`. **External** tarkoittaa, että merkintä puuttuu. Pelkkä merkintä ei varmista asennettua firmwarea. DevEUI näkyy laitteen nimen työkaluvihjeessä.
- **New device…** luo paikallisen suunnitelman. Valitse lähtömalli, kortti, virrankäyttö, anturi ja payload. Kohdesovelluksen ja profiilin voi valita haetuista tiedoista myöhemmin. **Edit…** muokkaa suunnitelmaa ja **Clone…** luo siitä itsenäisen kopion. Kortin tai anturin vaihto palauttaa suosituspinnit, joten tarkista oma johdotus ennen tallennusta.
- Aloita kehityskortilla ja vaihda kopioon aurinkokennolla toimiva piirilevy. Akun mittaukseen ehdotetaan GPIO34:ää ja jakajan maaohjaukseen GPIO32:ta. Jakaja aktivoidaan mittauksen ajaksi. Tarkista lepotilan jännitteet ja virrankulutus omalla kortilla.
- Mallit luetaan [YAML-luettelosta](templates/catalog.yaml). Suunnitelmat ja laiteluettelot säilyvät Qt:n paikallisessa sovellushakemistossa tiedostossa `devices.sqlite3`. Tallennus vaikuttaa vain paikalliseen suunnitelmaan.
- **Registered** tarkoittaa, että palvelin on rekisteröinyt laitteen. **Provisioned** näkyy USB-kuittauksen tai vahvistetun mittauksen jälkeen. Aiemmin käyttöönotetuille laitteille paina **Refresh inventory**. Tähti tarkoittaa, että tila päätellään sovelluksen, nimen, laiteprofiilin ja hallintatunnisteen perusteella yksikäsitteisestä osumasta.

## MCP9808-lämpötilan pöytätesti

Tarvitset USB-virralla toimivan ESP32-WROOM-32D-kehityskortin, MCP9808-moduulin osoitteessa `0x18` ja RFM95W-radion (868 MHz). Kytke antenni ennen virran kytkemistä. Käytä molemmille moduuleille 3,3 V:n syöttöä, yhteistä maata ja I²C-väylällä ylösvetoja 3,3 volttiin. Pidä MCP9808:n osoitepinnit alhaalla. Radion syötön tulee pysyä vakaana myös lähetyksessä.

| Moduuli | Signaali → ESP32 GPIO |
|---|---|
| MCP9808 | SDA → 21, SCL → 22 |
| RFM95W | SCK → 18, MOSI → 23, MISO → 19, NSS → 5 |
| RFM95W | DIO0 → 4, DIO1 → 26, RESET → 14 |

1. Valitse **Devices → New device → MCP9808 temperature bench** ja anna nimi. Käytä kehityskorttia ja Normal-virrankäyttöä. Tarkista pinnit ja mittausväli ja tallenna.
2. Valitse suunnitelma ja avaa **Build / USB… → Build MCP9808 firmware**. Käännös tuottaa tiedoston `firmware/.pio/build/mcp9808_bench/firmware.bin`. Uusi käännös korvaa edellisen saman kohteen binäärin. Sulje sarjamonitori, valitse USB-portti ja paina **Build and upload via USB…**. Vahvistuksen jälkeen sovellus kääntää valitun suunnitelman ja ohjelmoi kortin.
3. Valitse **Start serial monitor** ja paina ESP32:n EN-painiketta. Monitori vapauttaa portin, kun suljet ikkunan tai aloitat käännöksen. Vaihtoehtoisesti pysäytä monitori ja aja repositorion juuressa `.venv/bin/pio device monitor --port /dev/ttyUSB0 --baud 115200` oman porttisi nimellä ja paina EN. Tarkista DevEUI, radion alustuksen tulos 0 ja lämpötila. Anturivirhe estää mittauksen lähettämisen. Ilman avaimia laite tulostaa arvot paikallisesti. Kortti pysyy hereillä ja käyttää valittua mittausväliä, oletuksena 60 sekuntia.
4. Valitse **ChirpStack connections → Test connection**. Käytä tenantin API-avainta, jolla voi listata sovellukset ja laitteet, tehdä rekisteröinnin ja lukea mittaukset. **Refresh inventory** tallentaa luettelon paikallisesti. Avaa **Build / USB…** uudelleen, valitse portti, käynnistä monitori ja paina EN. Avaa **Provision device…**. Tarkista tunnistettu DevEUI ja palvelin. Valitse sovellus tai anna uuden sovelluksen nimi. Ehdotettu JoinEUI on paikallinen testiarvo. Käytä omaa osoitettua JoinEUI:ta, jos sellainen on saatavilla.
5. Pidä **Provision device…** -ikkunan **Find or create dedicated MCP9808 profile** -valintaruutu valittuna. Automaattihaku ohittaa suunnitelmaan aiemmin tallennetun profiilin. Poista valinta vain, jos haluat valita olemassa olevan profiilin käsin. **Check device and profile** lukee tenantin laiteluettelon ja tarkistaa EU868-, Class A-, OTAA-, MAC 1.0.4- ja RP002-1.0.4-asetukset, lähetysvälin, JavaScriptin ja mittauskentät. Tarkista ja vahvista luotavat kohteet. Ohjattu toiminto luo AppKeyn, kirjoittaa liittymistiedot USB:n kautta ja käynnistää kortin uudelleen. Odota OTAA-liittymistä ja ensimmäistä dekoodattua lämpötilaa. Päivitä laiteluettelo nähdäksesi rekisteröidyn laitteen.
6. fPortin 2 viesti on etumerkillinen kahden tavun kokonaisluku merkitsevin tavu ensin. Yksikkö on 1/16 °C. `01 91` antaa 25,0625 °C ja `FF AC` −5,25 °C kenttään `temp`.

**Ensiasennus.** Lataa tämä firmware kerran, vaikka aiempi sarjamonitoriversio jo toimii. Uusi versio ohittaa `mcp9808.local.h`-tiedoston. Olemassa olevat liittymistiedot tai nonce-tiedot estävät uusien avainten kirjoittamisen. Älä käytä tätä menettelyä vanhaa avaintiedostoa käyttävän aktiivisen laitteen siirtämiseen. Sama binääri käy samalla kytkennällä ja mittausvälillä toimiviin kortteihin. Suunnitelmaan tallentuvat kohteiden tunnisteet. Kortti säilyttää JoinEUI:n, AppKeyn ja liittymislaskurit NVS-muistissa. Suojaa fyysinen pääsy USB-porttiin ja flash-muistiin. Ilman TLS:ää API-avain ja AppKey kulkevat verkossa salaamattomina. Käytä luotettua testiverkkoa tai ota TLS käyttöön.

**Varmistus ja virhetilanteet.** Dekooderi palauttaa lisäksi merkkijonon `bench_sample`, joka sisältää rekisteröintikohtaisen tunnisteen ja lämpötilan. Sovellus tarkistaa arvon GetMetrics-kutsulla myös 0 °C:ssa. Jos mittaus puuttuu, tarkista sarjaloki, yhdyskäytävä ja ChirpStackin tapahtumat. Jos USB-kuittaus puuttuu, pidä ikkuna auki ja yritä uudelleen samalla kortilla. Tarkista palvelinvirheen jälkeen laiteluettelo ja OTAA-avaimet ennen jatkamista. Sovellus ei korvaa aiempaa rekisteröintiä eikä nollaa nonce-tietoja.

### MCP9808:n Wi-Fi-päivitys

1. **Päivitä aiemmin USB:llä käyttöönotettu kortti kerran.** Valitse alkuperäinen suunnitelma, säilytä kytkentä ja valitse **Build / USB… → Build and upload via USB…**. Älä tyhjennä flash-muistia tai toista OTAA-käyttöönottoa. Osiotaulu säilyy ennallaan. Laite liittyy verkkoon uudelleen käynnistyksen jälkeen.
2. Syötä **ChirpStack connections…** -ikkunassa 2,4 GHz:n verkon SSID (1–32 UTF-8-tavua), verkon salasana ja erillinen vahva OTA-salasana (kumpikin 8–63 UTF-8-tavua). Salasanojen tallennus tietokoneelle on vapaaehtoista. Käynnistä USB-sarjamonitori, paina EN ja valitse **Wi-Fi OTA… → Configure Wi-Fi and OTA via USB…**. Tarkista DevEUI ja SSID. Pidä **Hold to show** painettuna nähdäksesi yhden salasanan kerrallaan. Voit korjata arvot ennen valintaa **Write to ESP32 via USB**. Tallenna korjaukset avainnippuun erikseen yhteysasetuksissa. Kortti tarkistaa tallennuksen lukemalla arvot takaisin. Wi-Fi-salasana testataan verkkoon liityttäessä ja OTA-salasana päivityksen aikana. Vasta tämä USB-vaihe kirjoittaa salasanat kortille erilliseen NVS-alueeseen `mcp-wifi`. Kuittauksen jälkeen sovellus tallentaa OTA-päivityksissä käytettävän DevEUI:n paikalliseen suunnitelmaan.
3. Kokeile ensin **Start OTA via USB**. Kortti ilmoittaa IP-osoitteensa ja avaa päivitysikkunan 1–15 minuutiksi (oletus 5). Mittaukset keskeytyvät huollon ajaksi. Jos yhteys epäonnistuu tai aika loppuu, Wi-Fi sammuu ja mittaukset jatkuvat.
4. Etäkäytössä testaa ensin tallennetun tenantin yhteys valinnalla **Test connection**. Valitse **Queue OTA via ChirpStack…**. Kuittaamaton Class A -komento porttiin 1 sisältää tavut `02 MM`, joista MM on minuuttimäärä (esim. `02 05`). Toimitus riippuu laitteen lähetyksestä ja jonon tilanteesta. Aika alkaa Wi-Fi-yhteyden muodostuttua. Vältä päällekkäisiä komentoja.
5. Valitse samassa luotetussa lähiverkossa **Build and upload over Wi-Fi…** päivitysikkunan aikana. Jos `.local`-nimi ei toimi, syötä kortin IP-osoite. Sovellus kääntää ohjelmiston, tarkistaa kohteen DevEUI:n, siirtää binäärin ja vertaa käynnistyneen ohjelmiston tarkistussummaa. Tarkistus auttaa välttämään erehdyksiä. ArduinoOTA ei salaa siirtoa eikä varmista ohjelmiston allekirjoitusta. Suojaa pääsy USB-porttiin ja flash-muistiin.
6. Pidä virta kytkettynä. Yhteys käyttää kortin UDP-portteja 3232 ja 3234 sekä kortilta tietokoneen TCP-porttiin 3233 avattavaa yhteyttä. Jos käynnistystä ei voida vahvistaa esimerkiksi IP-osoitteen vaihduttua, tarkista sarjaloki ja uudet ChirpStack-lähetykset ennen uusintaa. Palautus onnistuu edelleen USB:n kautta.

**Verkon nimi.** Asetukset ja USB-kirjoitus näyttävät SSID:n pituuden UTF-8-tavuina. Sovellus poistaa nimen alusta ja lopusta rivinvaihdot. Se ilmoittaa muista ohjausmerkeistä ja näkymättömistä muotoilumerkeistä ennen tallennusta. Välilyönnit ja salasanat säilyvät sellaisinaan.

**Testi ilman USB:tä.** Pidä kortti virroissa. Kun olet lisännyt komennon jonoon, odota seuraavaa lähetystä ja Wi-Fi-yhteyden muodostumista. Valitse **Check OTA host**. Sovellus kysyy paikallisverkon kautta laitteen DevEUI:n. Tarkistus ei käynnistä päivitystä. Jos nimi ei ratkea, käytä reitittimen näyttämää IP-osoitetta. Voit toistaa tarkistuksen lisäämättä uutta komentoa jonoon. Vihreä kuittaus näkyy vasta päivityksen jälkeen, kun käynnistyneen laitteen DevEUI ja ohjelmiston tarkistussumma täsmäävät.

**Wi-Fi-yhteyden vianhaku.** Valitse **Wi-Fi debug for USB start** ja **Start OTA via USB**. Tämä valinta vaatii päivitetyn laiteohjelmiston. Vanhan version voi päivittää ilman valintaa. Skannaus näyttää lähiverkkojen nimet ja tavut sarjalokissa. Poista tunnistetiedot ennen lokin jakamista. `MATCH` kertoo, mitkä tukiasemat vastaavat tallennettua SSID:tä. `LINK_FAILED` viittaa tukiasemayhteyden puuttumiseen ja `DHCP_TIMEOUT` IP-osoitteen puuttumiseen.

**USB-portin käyttöoikeudet Linuxissa.** Lista piilottaa numeroidut `/dev/ttyS`-portit. Portin voi edelleen kirjoittaa käsin. Jos saat virheen `Permission denied`, tarkista portin ryhmä komennolla `ls -l /dev/ttyUSB0` käyttäen oman porttisi nimeä. Jos ryhmä on `dialout` ja jäsenyys puuttuu, suorita päätteessä `sudo usermod -aG dialout "$USER"`. Kirjaudu kokonaan ulos työpöydältä ja takaisin sisään. Tarkista jäsenyys komennolla `id -nG` ja yritä latausta uudelleen.

## Dokumentaation kielet

Koodin kommentit, testit, tekniset selvitykset ja muu GitHubin kehitysaineisto kirjoitetaan englanniksi. README ja käyttöohjeet ylläpidetään erillisinä englannin- ja suomenkielisinä tiedostoina. Käyttöohjeet tulevat polkuihin `docs/user-guide.md` ja `docs/user-guide.fi.md`, kun ensimmäinen työnkulku on käytettävissä.

## Repositorion rakenne

| Polku | Sisältö |
|---|---|
| `app/pyproject.toml` | Python-paketti, CLI- ja GUI-käynnistyspisteet sekä valinnainen PySide6-riippuvuus. |
| `app/src/lorawan_manager/core/` | Yhteinen käyttöönotto-, PlatformIO-, USB-, ChirpStack- ja OTA-logiikka. |
| `app/src/lorawan_manager/cli.py` | Komentorivityökalu kehitykseen ja automatisointiin. |
| `app/src/lorawan_manager/gui/` | Qt Widgets -käyttöliittymä. Ohjattu asennus, työn eteneminen, loki ja kenttäkohtaiset työkaluvihjeet. |
| `firmware/` | PlatformIO-projekti, build-kohteet, mittausajurit, sarjaportin asetusprotokolla, NVS ja Wi-Fi-OTA. |
| `profiles/` | Kortti- ja laitemallit, suositellut pinnit ja tuetut payload-versiot. |
| `payloads/` | Versioidut tavuformaatit, ChirpStack-koodekit ja testivektorit. |
| `tests/` | Sovelluksen, koodekkien ja keskeytyneen käyttöönoton testit. |
| `.github/workflows/` | Firmwarebuildit ja testit pull requesteille. |
| `LICENSE` | Projektin oma koodi MIT-lisenssillä. |

CLI ja GUI kutsuvat samoja Python-toimintoja. GUI ajaa käännökset ja siirrot taustalla ja näyttää etenemisen sekä virheet. Sovellus asentaa kiinnitetyn PlatformIO Core -version omaan Python-virtuaaliympäristöönsä ja lataa build-kohteen tarvitsemat työkalut ja kirjastot. Ensimmäinen build käyttää salaojaprojektin `esp32dev`-asetusta pohjana.

Tavoitteena on yksi sovellusbinääri per yhteensopiva build-kohde. Kohteen määrittävät muun muassa ESP32-perhe, flash-koko, osiointi ja mukaan käännetyt ajurit. Laitemalli, ajurin valinta tuettujen ajurien joukosta ja sallitut GPIO-asetukset tulevat NVS:stä. Binäärin mukana pidetään tieto build-kohteesta, firmwareversiosta ja tuetuista NVS- ja payload-versioista.

## Tuodun firmwaren käännös ja testit

Firmware tuotiin [salaoja-anturin repositorion commitista `890d4b3`](https://github.com/ollavarma-create/lorawan-foundation-drain-sensor/tree/890d4b34fb9b135dcbd34c697629ca5ac21b0bcd). Aja seuraavat komennot repositorion juuresta, kun PlatformIO Core 6.1.18 ja Node.js ovat käytettävissä:

```sh
pio run --project-dir firmware --environment esp32dev
node --test tests/drain-decoder.test.cjs
```

Käännös tuottaa tiedoston `firmware/.pio/build/esp32dev/firmware.bin`. Käännös onnistuu myös tunnusten paikkamerkeillä. Kopioi ennen pöytälaitteen ohjelmointia `firmware/src/secrets.example.h` tiedostoksi `firmware/src/secrets.local.h` ja määritä paikalliset tunnukset. Prototyypin elektrodikytkennässä ja akkumittauksessa on tunnettuja puutteita.

## Salaoja-anturin pöytätesti

Tarvitaan USB-virtainen ESP32-WROOM-32D-kehityskortti, RFM95W 868 MHz -radio antenneineen ja kytkin tai hyppylanka. GPIO27 ehdotetaan vesitilan tuloksi ja tarkistetaan, että se on vapaa valitussa radio- ja korttiprofiilissa. Pöytätestissä GPIO27 käyttää ylösvetoa ja kytkin yhdistää sen maahan. Avoin kytkin vastaa kuivaa, suljettu märkää. Elektrodin heräte jätetään irti. Varsinaisen elektrodikytkennän logiikka ja akkumittaus validoidaan erikseen ennen kenttätestiä.

Säilytetään ensimmäisessä testissä salaojaprojektin kaksitavuinen payload. Ensimmäinen tavu on vesitila ja toisessa käytetään kiinteää, dokumentoitua akkutestin arvoa. Esimerkkivektorit ovat `00 32` (kuiva) ja `01 32` (märkä). Molempien akkuarvo 50 % on simuloitu.

| Vaihe | Hyväksymisehto |
|---|---|
| Käännös ja USB | Sovellus asentaa käännösympäristön, rakentaa firmwaren, ohjelmoi kortin ja lukee DevEUI:n. |
| Käyttöönotto | Laitekohtaiset asetukset ovat NVS:ssä. Laite näkyy valitussa ChirpStackin testisovelluksessa, liittyy OTAA:lla ja lähettää ensimmäisen uplinkin. |
| Uplink | Molemmat kytkimen asennot tuottavat odotetut raakatavut ja dekoodatun `water`-arvon. Näytetään myös viimeisimmän uplinkin aika. MQTT-tarkistus Home Assistantiin on valinnainen. |
| Downlink | ChirpStack hyväksyy lähetysvälin muutoksen jonoon. Käyttöönotto todennetaan laitteen ilmoittamasta asetuksesta tai seuraavien lähetysten ajoituksesta. Testataan myös uudelleenkäynnistyksen jälkeen. |
| OTA | Downlink avaa Wi-Fi-huoltotilan. Sovellus tarkistaa build-kohteen ja sovellusosion koon, siirtää binäärin ja todentaa uuden firmwareversion sekä seuraavan uplinkin samalla DevEUI:lla. Asetukset säilyvät. |

## Hallintasovelluksen käynnistys

Kloonaa repositorio ja käynnistä sovellus Gitin ja Pythonin avulla.

```sh
git clone https://github.com/ollavarma-create/lorawan-device-manager.git
cd lorawan-device-manager
python -m venv .venv
.venv/bin/python -m pip install -e 'app[gui]'
.venv/bin/lorawan-manager-gui
```

Salaojan pöytätestiohjelmiston voi kääntää komennolla `.venv/bin/lorawan-manager build`.

Aseta fyysistä testiä varten paikalliset tunnukset ennen käännöstä, kytke antenni ja käytä USB-virtaa. Kytke kytkin GPIO27:n ja maan väliin. Jätä elektrodin heräte irti. Kytke radio firmwaren pinnimääritysten mukaan, rekisteröi laite ChirpStackin testisovellukseen ja lataa dekooderi `payloads/drain-v1/decode.js`. Avoimella kytkimellä odotetaan payloadia `00 32` ja suljetulla `01 32`. Pöytäfirmware lukee GPIO:n ja käyttää kiinteää 50 prosentin akkuarvoa. GUI tuottaa binäärin. USB-ohjelmointi ja ChirpStack-rekisteröinti tehdään tässä versiossa käsin.

Pöytätestikohde tulostaa DevEUI:n nopeudella 115200 baud ja käyttää tuoreilla asetuksilla 60 sekunnin oletusväliä.

```sh
.venv/bin/pio run -d firmware -e drain_bench -t upload --upload-port /dev/ttyUSB0
.venv/bin/pio device monitor --port /dev/ttyUSB0 --baud 115200
```

## Yhteys ChirpStackiin

Avaa **ChirpStack connections…**. Avaa ChirpStack v4:n käyttöliittymässä käytettävä tenant, valitse **API Keys** ja luo tenantin API-avain. Kopioi tenantin UUID selaimen osoitteesta. Anna avain ja gRPC-osoite muodossa `palvelin:portti`. Tavallisessa suorassa asennuksessa portti on 8080. Valitse **Use TLS** palvelimen asetusten mukaan. Käytä salaamatonta yhteyttä vain luotetussa verkossa. **Test connection** hakee tenantin sovellukset ja laiteprofiilit.

Syötä OTA:ta varten olemassa olevan Wi-Fi-verkon nimi ja salasana sekä erillinen OTA-salasana. Osoite, tenantin UUID, TLS-valinta ja verkon nimi muistetaan paikallisesti. Valitse **Save Wi-Fi and OTA passwords**, jos haluat tallentaa salasanat käyttöjärjestelmän avainsäilöön. Tallennus korvaa aiemman verkon tiedot. **Forget saved passwords** poistaa ne. Kirjoita asetukset MCP9808-kortille erikseen kohdassa **Wi-Fi OTA…**. Tallenna ChirpStackin avain käyttöjärjestelmän avainsäilöön valitsemalla **Remember API key** ja painamalla **Apply API key preference**. Voit käyttää aiempaa avainta, jos sen arvo on tallessa. ChirpStack-sovellus ryhmittelee laitteet ja niiden integraatiot. Jokainen laite käyttää tenant-tason laiteprofiilia, joka määrää LoRaWAN-asetukset ja payload-dekooderin. Laitteen rekisteröinti ja USB-asetusten kirjoittaminen toteutetaan erikseen.

### Salaojan pöytäprofiili ja downlink-komennot

Testaa ensin yhteys kohdassa **ChirpStack connections… → Test connection**. Sulje asetukset, valitse paikallinen salaojan pöytätestisuunnitelma ja avaa **Drain tools…**. Tarkista käytössä oleva palvelin ja tenant ennen muutoksia.

**Check drain profile** vertaa radion asetuksia ja JavaScript-dekooderia salaojan pöytätestimalliin. Jos dekooderi poikkeaa mallista, yhteensopivuutta ei vahvisteta. **Create drain bench profile…** näyttää mallin ja pyytää vahvistuksen ennen tallennusta tenantille. Jos samanniminen ja yhteensopiva profiili löytyy, sovellus käyttää sitä. Käsin luotaessa **Copy drain decoder** kopioi koodin ChirpStackin Custom JavaScript -kenttään.

Kun laite on rekisteröity yhteensopivalla profiililla, valitse sovellus, paina **Load devices for downlink** ja valitse laite nimen ja DevEUI:n perusteella. Sovellus pyytää vahvistuksen ja lisää kuittaamattoman fPort 1 -komennon nykyiseen ChirpStack-jonoon.

| Komento | Payload | Laitteen toiminta |
|---|---|---|
| Lähetysvälin muutos | `01 HH LL`, big-endian, 60–65 535 sekuntia | Tallentaa uuden välin laitteelle. 60 sekuntia on `01 00 3C`. |
| Wi-Fi-OTA-tilan avaus | `02 MM`, 1–255 minuuttia | Avaa OTA-tilan vastaanottoa seuraavalla heräämisellä. 5 minuuttia on `02 05`. Määritä ensin Wi-Fi-asetukset laitteelle. |

Jonotus, toimitus ja toteutuminen ovat eri vaiheita. Profiilin 60 sekunnin odotettu uplink-väli on palvelimen käyttämä oletus. Downlink muuttaa laitteen omaa lepoväliä.

## Asetukset ja tunnisteet

NVS-kenttien nimet alla ovat ehdotus. Nykyinen salaojafirmware tukee jo lähetysvälin, JoinEUI:n ja AppKeyn tallentamista. Sarjaportin asetusprotokolla, Wi-Fi- ja OTA-asetukset sekä GPIO-valinnat kuuluvat ensimmäiseen sovitukseen. Protokolla näyttää asetusten tilan paljastamatta salasanoja tai avaimia lokissa.

| NVS-tieto | Käyttö |
|---|---|
| Asetusversion numero | Firmware validoi asetukset ja siirtää tunnetun vanhan version tarvittaessa uuteen rakenteeseen. |
| Laitemalli ja sallitut pinniylikirjoitukset | Valitsevat tuetun mittausajurin ja pinnit. Päällekkäiset varaukset sekä pinnin sopivuus tulo- tai lähtökäyttöön tarkistetaan. |
| JoinEUI ja AppKey | OTAA-liittymisen asetukset. Uudelle laitteelle luodaan yksilöllinen AppKey. LoRaWAN 1.0.x:n AppKey tallennetaan ChirpStack v4:n gRPC-rajapinnassa kenttään `nwk_key`. |
| Lähetysväli sekunteina | Aloitusarvo profiilista. Downlinkillä tehty muutos tallennetaan uudelleenkäynnistyksiä varten. |
| OTA käytössä, Wi-Fi-verkon nimi ja salasana sekä erillinen OTA-salasana | ESP32 liittyy huollon ajaksi olemassa olevaan Wi-Fi-verkkoon. |
| LoRaWAN-kirjaston pysyvä liittymistila | Firmware ylläpitää DevNonce-tilaa. Tavallinen OTA ja asetusten muokkaus säilyttävät sen. Laitteen uudelleenkäynnistys voi edellyttää uutta liittymistä, vaikka laskuri säilyy. |

DevEUI luetaan laitteelta. Kun firmware johtaa sen ESP32:n MAC-osoitteesta, sitä ei tarvitse syöttää eikä tallentaa erillisenä asetuksena. Hallintasovellus tarvitsee lisäksi ChirpStackin gRPC-osoitteen ja tenantin API-avaimen. Avaimen ja päivityksessä tarvittavan OTA-salasanan voi tallettaa käyttöjärjestelmän avainsäilöön. ChirpStackin sovellus ja laiteprofiili haetaan rajapinnasta. Laiteprofiilin koodekki tarkistetaan payload-version ja testivektorien avulla. Vieras koodekki merkitään varmistamattomaksi, jos yhteensopivuutta ei pystytä osoittamaan.

## Ohjattu käyttöönotto ja työkaluvihjeet

1. **Testaa ChirpStack-yhteys.** Yritä hakea avaimella näkyvät sovellukset ja laiteprofiilit.
2. **Tunnista laite USB:llä.** Valitse sarjaportti tarvittaessa ja lue DevEUI, kun yhteensopiva firmware on käynnissä.
3. **Valitse laitemalli ja ChirpStack-kohde.** Näytä suositellut pinnit ja dekooderin yhteensopivuus. Kysy OTA-asetukset, jos OTA otetaan käyttöön.
4. **Ohjelmoi ja rekisteröi.** Kirjoita laiteasetukset USB:n kautta ja rekisteröi sama DevEUI ja AppKey ChirpStackiin ennen ensimmäistä liittymistä. Jos työ keskeytyy, jatka samalla avaimella ja osoita, kumpi vaihe puuttuu.
5. **Odota ensimmäistä uplinkia.** Näytä erikseen, kun laite on rekisteröity, liittynyt verkkoon ja lähettänyt ensimmäisen mittauksen. Erota downlinkin jonotus asetuksen todennetusta käyttöönotosta.

Työkaluvihjeet noudattavat Ouman EH203 -sovelluksen periaatetta. Kentän vieressä kerrotaan, mitä asetus tekee ja mistä arvo tulee. Etenemisen estävä syy näytetään myös suoraan näkymässä.

| Kohta | Työkaluvihje |
|---|---|
| ChirpStackin osoite | Anna gRPC-palvelimen osoite ja portti. Testiyhteys näyttää, mitä sovelluksia API-avaimella voi käyttää. |
| API-avain | Luo avain ChirpStackissa käytettävän tenantin alle. Hallintasovellus käyttää sitä laiterekisteriin ja downlink-jonoon. |
| DevEUI | Laitteen LoRaWAN-tunniste. Sovellus lukee sen ESP32:lta USB:n kautta. |
| AppKey | Laitteen salainen liittymisavain. Sama avain kirjoitetaan ESP32:lle ja ChirpStackiin. |
| Laiteprofiili | Määrittää LoRaWAN-asetukset ja dekooderin. Dekooderin pitää ymmärtää firmwaren lähettämä payload-versio. |
| GPIO27 | Pöytätestissä avoin kytkin tarkoittaa kuivaa. Kytkin GPIO27:n ja maan välissä tarkoittaa märkää. |
| OTA:n Wi-Fi-verkko | Verkko, johon ESP32 liittyy päivitystä varten. Tietokoneelta pitää olla yhteys laitteeseen tässä verkossa. |
| OTA-salasana | Varmistaa päivityksen lähettäjän. Tämä on laitteen OTA-asetus, Wi-Fi-verkolla on oma salasanansa. |
| Downlink jonossa | Nukkuva Class A -laite voi vastaanottaa komennon seuraavan uplinkin jälkeen. Jonossa näkyvä komento odottaa vielä toimitusta. |

### DevNonce-virheen ohje

Kun ChirpStack kertoo, että DevNonce on jo käytetty, näytä palvelimen ilmoittama syy ja pyydä tarkistamaan DevEUI sekä se, tyhjennettiinkö NVS USB-asennuksessa. Varoita koko flashin tyhjennyksestä etukäteen, koska laitteen laskuri ja palvelimen historia voivat sen jälkeen erota. Jos palautustoiminto lisätään, se kohdistetaan varmennettuun DevEUI:hin ja vahvistetaan erikseen. Downlink-jonon tyhjennys, laitteen aktivointitila ja DevNonce-historian tyhjennys ovat eri toimintoja.

## Toteutusjärjestys

1. Käännä nykyinen salaojafirmware toistettavasti ja testaa sen dekooderi molemmilla kytkintiloilla.
2. Toteuta paikallinen käännös, USB-asetukset ja ChirpStack-rekisteröinti CLI:llä. Kytke sama työnkulku Qt-näkymään.
3. Todenna downlink, OTA ja asetusten säilyminen samalla pöytälaitteella.
4. Laajenna ensimmäiseen I²C-anturiin, esimerkiksi MCP9808:aan. Testaa desimaalilämpötila omalla payload-versiollaan ennen BME280- ja AHT20 + BMP280 -profiileja.

## Lähtöaineisto

- [Salaoja-anturin firmware ja dekooderi](https://github.com/ollavarma-create/lorawan-foundation-drain-sensor)
- [BME280-ulkoanturin firmware ja OTA-ohje](https://github.com/ollavarma-create/lorawan-environment-sensor)
- [ChirpStack v4:n gRPC-rajapinta](https://www.chirpstack.io/docs/chirpstack/api/grpc.html)
- Aiemmista asennusmuistiinpanoista poimitaan Pi 5:n ja WM1302:n yhdyskäytävädiagnostiikka, MQTT-ketjun tarkistusjärjestys sekä USB- ja OTA-virheiden ratkaisut tilanteeseen sopiviksi ohjeiksi.
