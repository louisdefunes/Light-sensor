import argparse
import csv
import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ML_DIR = PROJECT_ROOT / "Machine Learning"
PROCESSING_DIR = PROJECT_ROOT / "processing"
sys.path.insert(0, str(ML_DIR))
sys.path.insert(0, str(PROCESSING_DIR))

from ML import get_transitions, load_model, predict_measurement
from buildDataset import SAMPLE_COUNT, load_recordings

DEFAULT_MODEL = ML_DIR / "modele" / "one_class_svm_40.joblib"
DEFAULT_OLD_SIGNALS = PROJECT_ROOT / "pomiary_testoweIGOR.csv"
DEFAULT_FRESH_SESSION = PROJECT_ROOT / "pomiary_testowe.csv"


def load_signal_rows(path: Path) -> list[list[int]]:
    signals = []
    with path.open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.reader(source)
        for line_number, row in enumerate(reader, start=1):
            if not row:
                continue
            try:
                signal = [int(value) for value in row]
            except ValueError as error:
                raise ValueError(
                    f"{path}, wiersz {line_number}: oczekiwano wartości 0 lub 1."
                ) from error

            if len(signal) != SAMPLE_COUNT:
                raise ValueError(
                    f"{path}, wiersz {line_number}: oczekiwano "
                    f"{SAMPLE_COUNT} próbek, otrzymano {len(signal)}."
                )
            if any(value not in (0, 1) for value in signal):
                raise ValueError(
                    f"{path}, wiersz {line_number}: sygnał musi zawierać "
                    "wyłącznie wartości 0 lub 1."
                )
            signals.append(signal)

    if not signals:
        raise ValueError(f"{path} nie zawiera żadnych sygnałów.")
    return signals


def summarize_results(
    label: str,
    results: list[tuple[bool, float]],
    threshold: float,
) -> None:
    scores = np.asarray([score for _, score in results], dtype=float)
    accepted_count = sum(accepted for accepted, _ in results)
    print(
        f"{label}: zaakceptowano {accepted_count}/{len(results)}; "
        f"średni score={scores.mean():.6f}; "
        f"zakres score=[{scores.min():.6f}, {scores.max():.6f}]; "
        f"próg={threshold:.6f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Offline'owy test klasyfikatora: stare sygnały użytkownika "
            "i losowy szum są oceniane względem świeżej referencji."
        )
    )
    parser.add_argument(
        "--old-signals",
        type=Path,
        default=DEFAULT_OLD_SIGNALS,
        help="CSV bez nagłówka: jeden binarny sygnał użytkownika na wiersz",
    )
    parser.add_argument(
        "--fresh-session",
        type=Path,
        default=DEFAULT_FRESH_SESSION,
        help="CSV sesji w formacie używanym przez buildDataset.py",
    )
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--fresh-index", type=int, default=0)
    parser.add_argument("--noise-trials", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    if args.noise_trials < 1:
        parser.error("--noise-trials musi być co najmniej 1")

    model = load_model(args.model)
    old_signals = load_signal_rows(args.old_signals)
    fresh_recordings = load_recordings(args.fresh_session)
    if not 0 <= args.fresh_index < len(fresh_recordings):
        parser.error(
            f"--fresh-index musi być w zakresie 0..{len(fresh_recordings) - 1}"
        )

    fresh_user, fresh_reference = fresh_recordings[args.fresh_index]
    if not get_transitions(fresh_reference):
        raise ValueError("Wybrana świeża referencja nie zawiera żadnych zmian.")

    threshold = float(model["acceptance_threshold"])
    print(f"Model: {args.model}")
    print(f"Świeża referencja: pomiar {args.fresh_index + 1}")
    print(f"Próg akceptacji: {threshold:.6f}")

    genuine_result = predict_measurement(model, fresh_user, fresh_reference)
    summarize_results("Świeży pomiar (kontrola)", [genuine_result], threshold)

    replay_results = [
        predict_measurement(model, old_user, fresh_reference)
        for old_user in old_signals
    ]
    summarize_results(
        f"Stare sygnały + świeża referencja ({len(old_signals)} prób)",
        replay_results,
        threshold,
    )

    rng = np.random.default_rng(args.seed)
    noise_results = []
    for _ in range(args.noise_trials):
        noise_user = rng.integers(
            0, 2, size=len(fresh_reference), dtype=np.int8
        ).tolist()
        noise_results.append(
            predict_measurement(model, noise_user, fresh_reference)
        )
    summarize_results(
        f"Szum binarny + świeża referencja ({args.noise_trials} prób)",
        noise_results,
        threshold,
    )


if __name__ == "__main__":
    main()
