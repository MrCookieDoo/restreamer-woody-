# Regie vanuit Restreamer

Open **Studio** op de Restreamer-hoofdpagina of ga naar `/ui/#/studio`.
De browser bedient de mixer in de lokale Studio-container. Ook na het sluiten van je browser blijft de hoofdstream draaien. De losse Core-kanalen en hun publicaties blijven afzonderlijk bedienbaar.

## Een eerste uitzending met zes camera’s

1. Voeg je netwerkbronnen toe in de gewone Restreamer-wizard. Koppel ze onder **Camera’s** in Studio. In de proefinstallatie op Windows kun je de werkende HLS-link van de oude installatie hergebruiken met `host.docker.internal:8080` en het originele pad. Het adres `127.0.0.1` binnen een nieuwe container verwijst naar die container zelf.
2. Klik eenmaal op **Hoofdkanaal gereedmaken**. Begin zonder externe publicatie. Rechts zie je de HLS-uitgang van Core met enkele seconden vertraging. Links zie je een voorbeeld van je ontwerp op 640 × 360, maximaal circa 7 beelden per seconde. Er komt geen geluid uit het ontwerp.
3. Kies **Scène → Vervang door sjabloon → 1 groot en 5 klein**. Selecteer een vak en kies bij **Kanaal** de camera. Staat die al ergens anders in de scène, dan wisselen de vakken. Er kunnen zes camera’s tegelijk in beeld uit maximaal dertien gekoppelde kanalen. Met **Maak hoofdcamera** kies je welk vak het hoofdgeluid en de snelle camerawissels volgt.
4. Voeg via **Laag toevoegen** tekst of een klok toe. Sleep de laag of de groene hoek in het voorbeeld. Vul voor nauwkeurig werk percentages in. Gebruik de pijlen in de lagenlijst om de volgorde te veranderen. Lagen met dezelfde groepsnaam verschuiven samen. Vergrendel wat moet blijven staan. Gebruik **Ongedaan** en **Opnieuw** voor de laatste vijftig ontwerpwijzigingen.
5. Geef het ontwerp een naam en een unieke alias en klik **Scène opslaan**. Dat bewaart een versie op de server. Klik **Neem live** of gebruik Ctrl+Enter buiten een invoerveld om het ontwerp en de mix met de gekozen overgang uit te zenden. **Directe cut** slaat de overgang over. Een overgang gebruikt het laatste beeld van de vorige scène en bewegend beeld van de volgende. Het nieuwe geluid schakelt direct mee.
6. Maak een tweede scène met het sjabloon **Pauze**. Schakel terug door een opgeslagen scène te selecteren en live te nemen. Met **Direct live bij scènekeuze** zet een klik op een opgeslagen scène deze meteen op de uitgang zolang het algemene wachtbeeld uitstaat. De knoppen **Direct 1 + 5** en **Direct volledig scherm** schakelen direct naar de klassieke indeling.
7. Test alle noodknoppen voordat je via **Open kanaal en publicaties** de hoofdstream publiceert. De encoder is ingesteld op 1920 × 1080, 25 fps, H.264 op 6 Mbit/s en AAC-stereo. Controleer de daadwerkelijk gemeten fps, het geluid en de HLS-weergave.

## Wat ziet de kijker?

| Bediening | Gevolg voor de hoofdstream |
| --- | --- |
| Laag verbergen | Bij het live nemen verdwijnt die laag inclusief het bijbehorende geluid. Een andere scène kan dezelfde bron tonen. |
| Verberg + demp | De camera krijgt direct haar eigen wachtbeeld of een zwart vak en wordt gedempt in iedere scène. Het kanaal zelf blijft draaien. Ook chat, automatische wissels en een herstart heffen de blokkering niet op. |
| Alles naar wachtbeeld | De hele uitgang wordt zwart en stil, ook tijdens een overgang of melding. De wachtrij wordt gewist en de chatregie wordt geblokkeerd. Neem bewust een scène live om te hervatten. |
| Vastzetten | Blokkeert chatwissels en automatische camerawissels. De beheerder houdt de handmatige bediening. |
| Overlays live bijwerken | Vervangt direct de algemene grafische lagen boven alle scènes. |
| Scène opslaan, hernoemen of wissen | Verandert het uitgezonden ontwerp niet. |

De noodknoppen werken op nieuw beeld en geluid dat de mixer maakt. Gebufferde video bij Core, platform of kijker kan nog zichtbaar zijn. Los gepubliceerde camera’s blijven zelfstandig uitzenden.

## Lagen, media en geluid

- **Media** importeert PNG, JPEG, WebP, MP4, WebM, MP3, WAV en AAC tot 32 MB per bestand en vijf minuten. Video wordt lokaal naar maximaal 1280 × 720 bij 25 fps geconverteerd. Houd rekening met extra opslag voor uitgepakte stereo-audio. Zet herhalen uit voor een eenmalige clip. Opnieuw live nemen start de clip opnieuw.
- **Scène** bevat de lagen van het ontwerp. **Alle scènes** bevat algemene grafische lagen. Een diavoorstelling gebruikt afbeeldingen uit de bibliotheek. De klok gebruikt de Amsterdamse tijd en bijvoorbeeld `%d-%m-%Y  %H:%M:%S`. De weerlaag gebruikt het handmatig ingevulde weerbericht. De doelstand telt ontvangen unieke volg- of lidmaatschapsevenementen bij een ingestelde beginstand op. Dit is geen actuele platformtelling.
- **Audio** volgt standaard de hoofdcamera. Voeg voor een eigen mix andere zichtbare bronnen toe, demp of verwijder het hoofdspoor en stel volume, vertraging en demping tijdens meldingen in. Dezelfde bron telt hooguit eenmaal mee. Een piekbegrenzer beschermt de uitgang. De meters en het geluid rechts volgen de live-uitgang. **Mix live bijwerken** werkt voor het huidige ontwerp zonder clips opnieuw te starten.
- **Automatische camerarotatie volgen** laat de bestaande ronde de cameravakken van de scène vullen. Zet dit uit voor vaste posities. De algemene ronde moet ook ingeschakeld zijn.
- **Exporteer** bewaart het ontwerp als JSON met bronverwijzingen. Bij import moeten de camera-ID’s en mediabestanden beschikbaar zijn. Import maakt een ontwerp in het voorbeeld. Maak een volledige volumeback-up voor overdracht naar een andere server.

## Meldingen en chat

Gebruik **Meldingen → Test alleen in voorbeeld** voor een stille proef. Kies per type een tekst met `{naam}`, `{aantal}` of `{bedrag}`, positie, kleuren, afbeelding, geluid, duur en animatie. Sla de vormgeving op. **Melding live tonen** toont direct een handmatige melding met de opgeslagen stijl, ook als platformmeldingen uitstaan. De wachtrij bevat maximaal vijftig wachtende meldingen. Pauzeren houdt de volgende melding tegen.

Voor echte meldingen zijn het chatbotprofiel en de [accountkoppeling](CHATBOT.md) nodig. Chatcommando’s en platformmeldingen hebben aparte schakelaars. Simulatiemodus voor commando’s onderdrukt geen ingeschakelde platformmeldingen. Zet **Meldingen tonen** per scène uit voor bijvoorbeeld de pauzescène.

## Bewaren en bijwerken

Bewaar je ontwerp voor je een andere scène kiest of de pagina sluit. Het actieve programma, de opgeslagen scènes, de mediabibliotheek en de camerablokkeringen staan in `studio-data`. Tijdelijke voorbeeldwijzigingen, de afspeelpositie van clips en de meldingswachtrij worden niet hersteld. Bij de eerste upgrade van databaseversie 1 naar 2 maakt de server naast de database een kopie met de extensie `.v1.bak`. Een oudere Studio kan versie 2 niet openen. Bewaar vóór de update ook de volumes en de bijbehorende `.env` volgens [INSTALL.md](INSTALL.md).

Test op de beoogde hardware met alle echte bronnen en de beoogde overlays. Veel transparante lagen of gelijktijdige clips verhogen de CPU-belasting. De mixer decodeert de gekoppelde camera’s ook wanneer ze buiten beeld staan om snel te kunnen schakelen. De editor gebruikt de ontvangen frames opnieuw. Test een volledige dag met je normale andere uitzendingen voordat je productie overzet.
