# Battery Charge Planner

Home Assistant-integration der ud fra elpriserne finder det **billigste tidspunkt at oplade husbatteriet fra nettet** og selv programmerer en **Growatt SPH** (fx SPH 3600) via **Solar Assistant**.

📖 **English documentation:** https://aalundrts.github.io/SolarInterface/

## Sådan virker det

1. Priserne læses fra en eksisterende pris-sensor med `raw_today`/`raw_tomorrow`-attributter – fx [Energi Data Service](https://github.com/MTrab/energidataservice) (kan inkludere nettarif og afgifter) eller [Nordpool](https://github.com/custom-components/nordpool). Både time- og kvarterpriser understøttes.
2. Ud fra batteriets aktuelle SoC, kapacitet, ladeeffekt og virkningsgrad beregnes hvor lang tid opladningen tager.
3. Det **billigste sammenhængende vindue** i de kendte priser (i dag + i morgen når de er udgivet) findes.
4. Når *Automatisk styring* er slået til, skrives vinduet til inverterens **Battery first tidsrum 1** sammen med stop-SoC, laderate og (valgfrit) AC-ladning. Inverteren lader så selv fra nettet i vinduet – også hvis Home Assistant skulle gå ned.
5. Efter vinduet slås tidsrummet fra igen, så det ikke gentages næste døgn.

Planen genberegnes hvert 5. minut og når prisen opdateres. Et vindue der er i gang flyttes aldrig.

Fordi Growatts tidsrum gentages dagligt, skrives et vindue først til inverteren når dets næste daglige forekomst er entydig (inden for ca. 24 timer minus vinduets længde).

## Krav

- Solar Assistant med MQTT og Home Assistant discovery slået til, samt **"Allow setting changes" = Enabled** under MQTT Broker i Solar Assistant.
- En pris-sensor (Energi Data Service anbefales i Danmark, område DK1/DK2).

## Installation

**HACS:** Tilføj dette repository som *custom repository* (type: Integration), installer *Battery Charge Planner* og genstart Home Assistant.

**Manuelt:** Kopier `custom_components/battery_charge_planner` til `config/custom_components/` og genstart.

Tilføj derefter integrationen under *Indstillinger → Enheder og tjenester → Tilføj integration → Battery Charge Planner*.

## Opsætning

| Felt | Standard | Beskrivelse |
| --- | --- | --- |
| Elpris-sensor | – | Sensor med `raw_today`/`raw_tomorrow` |
| SoC-sensor | `sensor.growatt_sph_battery_state_of_charge` | |
| Batterikapacitet | 6 kWh | |
| Ladeeffekt fra nettet | 3 kW | SPH 3600 lader med ca. 3 kW |
| Ladevirkningsgrad | 92 % | |
| Mål for SoC | 100 % | Skrives også som *Battery first stop charge* |
| Maksimal pris | tom | Oplad kun hvis vinduets gennemsnitspris er ≤ denne |
| Minimal besparelse | 0 | Krævet forskel mellem periodens og vinduets gennemsnitspris |
| Tidsrum 1 start/slut/aktiv | `select.growatt_sph_battery_first_slot_1_start` / `_end` / `switch.growatt_sph_battery_first_slot_1_enabled` | |
| Tidsrum 2 start/slut/aktiv | tom | Valgfri – gør det muligt at lade hen over midnat (fx 23–02). Uden tidsrum 2 holdes vinduer inden for ét døgn |
| Stop-SoC entitet | `number.growatt_sph_battery_first_stop_charge` | Valgfri |
| Laderate entitet / værdi | `number.growatt_sph_battery_first_charge_rate` / 100 % | Valgfri |
| AC-ladning kontakt | tom | Valgfri – angiv hvis din Solar Assistant eksponerer en *AC charge*-kontakt |

Tjek de præcise entitets-id'er under *Indstillinger → Enheder → Solar Assistant*. Alt kan ændres senere via *Konfigurer*.

> ⚠️ Integrationen overtager Battery first tidsrum 1 (og tidsrum 2 hvis valgt). Brug ikke de tidsrum til andet.

## Entiteter

| Entitet | Beskrivelse |
| --- | --- |
| `switch.<navn>_automatisk_styring` | Slå automatisk styring af inverteren til/fra (starter slukket) |
| `sensor.<navn>_status` | `planned`, `waiting`, `scheduled`, `charging`, `battery_full`, `price_too_high`, `spread_too_small`, `no_prices`, `no_soc`, `error` |
| `sensor.<navn>_ladestart` / `_ladeslut` | Det planlagte vindue |
| `sensor.<navn>_gennemsnitspris_i_ladevindue` | Gennemsnitspris i vinduet |
| `sensor.<navn>_gennemsnitspris_for_perioden` | Gennemsnitspris for resten af de kendte priser |
| `sensor.<navn>_estimeret_ladeomkostning` | Energi × gennemsnitspris |
| `sensor.<navn>_energi_fra_nettet` | kWh fra nettet |
| `binary_sensor.<navn>_ladevindue_aktivt` | Tændt mens vinduet kører |

Med *Automatisk styring* slukket beregnes planen stadig, så sensorerne kan bruges i egne automationer.

## Udvikling

Home Assistant kører ikke på Windows, så kør testene i Linux/WSL:

```bash
uv venv -p 3.14 ~/bcp-venv
uv pip install -p ~/bcp-venv/bin/python pytest-homeassistant-custom-component
~/bcp-venv/bin/python -m pytest
```

`tests/test_planner.py` (selve planlægningslogikken) kræver kun `pytest` og kan også køres på Windows.
