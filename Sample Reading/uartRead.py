import time
import sys
import statistics
from pathlib import Path

import serial

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ML_DIR = PROJECT_ROOT / "Machine Learning"
sys.path.insert(0, str(ML_DIR))

from ML import DEFAULT_MODEL, load_model, predict_measurement

PORT = "COM3"
BAUD_RATE = 115200
SAMPLE_COUNT = 1000
FRAME_TIMEOUT_SECONDS = 5

START = 0xAA
END = 0xBB
FRAME_SIZE = SAMPLE_COUNT * 2

ITERATIONS = 10

def read_exactly(ser, size, deadline):
    data = bytearray()
    while len(data) < size and time.monotonic() < deadline:
        chunk = ser.read(size - len(data))
        if chunk:
            data.extend(chunk)
    if len(data) != size:
        return None
    return data


def read_measurement(ser):
    while True:
        marker = ser.read(1)
        if not marker:
            continue
        if marker[0] != START:
            continue

        deadline = time.monotonic() + FRAME_TIMEOUT_SECONDS
        payload = read_exactly(ser, FRAME_SIZE, deadline)
        end_marker = read_exactly(ser, 1, deadline)
        if payload is None or end_marker != bytes([END]):
            print("Niekompletna lub uszkodzona ramka; czekam na następną.")
            continue
        if any(value not in (0, 1) for value in payload):
            print("Ramka zawiera nieoczekiwane wartości; pomijam.")
            continue

        return payload[:SAMPLE_COUNT], payload[SAMPLE_COUNT:]


def main():
    model_bundle = load_model(DEFAULT_MODEL)
    print(f"Wczytano model: {DEFAULT_MODEL}")
    if model_bundle["target_acceptance_rate"] is None:
        print(
            f"Próg akceptacji: {model_bundle['acceptance_threshold']:.6f} "
            "(bez kalibracji; natywny próg OneClassSVM)"
        )
    else:
        print(
            f"Próg akceptacji: "
            f"{model_bundle['acceptance_threshold']:.6f} "
            f"(cel dla własnych pomiarów: "
            f"{model_bundle['target_acceptance_rate']:.0%})"
        )

    scores = []
    with serial.Serial(PORT, BAUD_RATE, timeout=0.5) as ser:
        ser.reset_input_buffer()
        print(f"Połączono z {ser.name}; oczekiwanie na ramkę pomiarową.")

        measurement_number = 0
        for i in range(ITERATIONS):
            user_signal, reference_signal = read_measurement(ser)
            measurement_number += 1
            print(
                f"Pomiar {measurement_number}: "
                f"odebrano po {len(user_signal)} próbek każdego sygnału."
            )
            print("Sygnał użytkownika:", list(user_signal))
            print("Sygnał referencyjny:", list(reference_signal))
            accepted, score = predict_measurement(
                model_bundle,
                list(user_signal),
                list(reference_signal),
            )

            scores.append(score)
            
            print(f"Wynik modelu: {score:.6f}")
            print(
                f"Próg: {model_bundle['acceptance_threshold']:.6f} "
                f"({'powyżej' if accepted else 'poniżej'})"
            )
            print("Access Granted" if accepted else "Access Denied")
        print("Średni wynik: ", statistics.mean(scores))


if __name__ == "__main__":
    main()
