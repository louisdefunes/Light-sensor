# Diagramy architektury

Repozytorium ma dwa istotnie rozne warianty implementacji. Diagramy nie lacza
ich w jeden niespójny widok.

## Wariant wspólny

- `01-kontekst-systemu.puml` — sprzet, uzytkownik i granica UART/komputer.
- `architektura.drawio` — krótki widok porownawczy branchy.
- `05-przeplyw-esp32-czujnik-ogolny.puml` — dwa logiczne zadania ESP32,
  bodziec LED, odpowiedz czujnika, kalibracja tla, binaryzacja i UART.
- `06-przeplyw-python-raspberry-pi-ogolny.puml` — odbior danych, CSV,
  przygotowanie cech, trening/kalibracja oraz klasyfikacja w Pythonie.

## Gałąź `main`

- `02-moduly-firmware-main.puml` — osobne zadanie LED i zadanie wysylajace.
- `03-przeplyw-akwizycji-main.puml` — 1000 stanow 0/1 i ramka
  `0xAA + 1000 bajtow + 0xBB`.
- `04-przeplyw-danych-i-analizy-main.puml` — buildDataset po nazwach osób,
  SVC i OneClassSVM.

## Gałąź `Experiment/with/random/sequences`

- `02-moduly-firmware-random.puml` — sterowanie LED bezposrednio podczas
  akwizycji i losowa sekwencja referencyjna.
- `03-przeplyw-akwizycji-random.puml` — dwa wektory po 1000 stanow oraz ramka
  `0xAA + 2000 bajtow + 0xBB`.
- `04-przeplyw-danych-i-analizy-random.puml` — CSV z `user_signal` i
  `reference_signal`, model OneClassSVM i ocena on-line.

## Ustawienia wspólne

- Firmware obu wariantów konfiguruje ADC w trybie oneshot.
- UART0 jest na 115200 b/s, 8 bitach danych, bez parzystosci i 1 bicie stopu.
