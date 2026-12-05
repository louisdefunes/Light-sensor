import argparse
import csv
import re
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM


SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
DEFAULT_DATASET = PROJECT_ROOT / "processing" / "dataset.csv"
DEFAULT_MODEL = SCRIPT_DIR / "one_class_svm.joblib"
SAMPLE_PERIOD_MS = 10.0
MAX_RESPONSE_DELAY_MS = 2000.0
NU = 0.1
CALIBRATION_FRACTION = 0 #0.2
TARGET_ACCEPTANCE_RATE = 1 #0.9
EXPERIMENT_DATASET_SIZES = (50, 40, 30, 20, 10)
EXPERIMENT_RANDOM_SEED = 42
SAMPLE_COLUMN = re.compile(r"^(user|reference)_sample_(\d+)$")
FEATURE_NAMES = (
    "matched_transition_ratio",
    "mean_response_delay_ms",
    "std_response_delay_ms",
    "extra_transition_ratio",
    "response_polarity",
)


def load_recordings(path: Path) -> list[tuple[list[int], list[int]]]:
    with path.open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if not reader.fieldnames or "label" not in reader.fieldnames:
            raise ValueError(f"{path} musi zawierać kolumnę 'label'.")

        columns: dict[str, list[tuple[int, str]]] = {
            "user": [],
            "reference": [],
        }
        for column in reader.fieldnames:
            match = SAMPLE_COLUMN.fullmatch(column)
            if match:
                signal_name, index_text = match.groups()
                columns[signal_name].append((int(index_text), column))

        for signal_name in columns:
            columns[signal_name].sort()
        if not columns["user"] or len(columns["user"]) != len(columns["reference"]):
            raise ValueError(
                f"{path} musi zawierać jednakową liczbę kolumn "
                "'user_sample_NNN' i 'reference_sample_NNN'."
            )
        if [index for index, _ in columns["user"]] != list(
            range(len(columns["user"]))
        ) or [index for index, _ in columns["reference"]] != list(
            range(len(columns["reference"]))
        ):
            raise ValueError(f"{path} musi mieć ciągłe indeksy próbek od zera.")
        rows = list(reader)

    if not rows:
        raise ValueError(f"{path} nie zawiera pomiarów.")

    recordings = []
    for row_number, row in enumerate(rows, start=2):
        try:
            label = int(row["label"])
            user_signal = [int(row[column]) for _, column in columns["user"]]
            reference_signal = [
                int(row[column]) for _, column in columns["reference"]
            ]
        except (TypeError, ValueError, KeyError) as error:
            raise ValueError(
                f"{path}, wiersz {row_number}: nieprawidłowa etykieta lub próbka."
            ) from error

        if label != 1:
            raise ValueError(
                f"{path}, wiersz {row_number}: OneClassSVM w tym skrypcie "
                "uczy się wyłącznie na własnych pomiarach z etykietą 1."
            )
        if any(value not in (0, 1) for value in user_signal + reference_signal):
            raise ValueError(
                f"{path}, wiersz {row_number}: sygnały muszą zawierać "
                "wyłącznie wartości 0 lub 1."
            )
        recordings.append((user_signal, reference_signal))

    return recordings


def get_transitions(signal: list[int]) -> list[tuple[int, int]]:
    return [
        (index, signal[index] - signal[index - 1])
        for index in range(1, len(signal))
        if signal[index] != signal[index - 1]
    ]


def extract_response_features(
    user_signal: list[int],
    reference_signal: list[int],
    max_response_delay_ms: float = MAX_RESPONSE_DELAY_MS,
) -> list[float]:

    reference_events = get_transitions(reference_signal)
    user_events = get_transitions(user_signal)

    if not reference_events:
        raise ValueError("Sygnał referencyjny nie zawiera żadnych zmian.")

    max_lag = int(max_response_delay_ms / SAMPLE_PERIOD_MS)
    best = None

    # Polaryzacja -1 oznacza, że reakcja czujnika zmienia się
    # w przeciwnym kierunku niż stan referencyjny.
    for polarity in (1, -1):
        unmatched_user_events = set(range(len(user_events)))
        delays = []

        for reference_index, reference_direction in reference_events:
            candidates = []

            for user_event_index in unmatched_user_events:
                user_index, user_direction = user_events[user_event_index]
                delay = user_index - reference_index

                if (
                    0 <= delay <= max_lag
                    and user_direction == reference_direction * polarity
                ):
                    candidates.append((delay, user_event_index))

            if candidates:
                delay, matched_index = min(candidates)
                delays.append(delay * SAMPLE_PERIOD_MS)
                unmatched_user_events.remove(matched_index)

        matched_ratio = len(delays) / len(reference_events)
        mean_delay = (
            sum(delays) / len(delays)
            if delays
            else max_response_delay_ms
        )
        variance = (
            sum((delay - mean_delay) ** 2 for delay in delays) / len(delays)
            if delays
            else 0.0
        )
        extra_ratio = len(unmatched_user_events) / len(reference_events)

        features = [
            matched_ratio,
            mean_delay,
            variance**0.5,
            extra_ratio,
            float(polarity),
        ]
        candidate_rank = (len(delays), -mean_delay)

        if best is None or candidate_rank > best[0]:
            best = (candidate_rank, features)

    return best[1]

def make_feature_matrix(
    recordings: list[tuple[list[int], list[int]]],
    max_response_delay_ms: float = MAX_RESPONSE_DELAY_MS,
) -> np.ndarray:
    return np.asarray(
        [
            extract_response_features(user, reference, max_response_delay_ms)
            for user, reference in recordings
        ],
        dtype=float,
    )


def train_model(
    dataset_path: Path,
    model_path: Path,
    nu: float,
    max_response_delay_ms: float,
    calibration_fraction: float,
    target_acceptance_rate: float,
) -> None:
    recordings = load_recordings(dataset_path)
    _train_model_from_recordings(
        recordings,
        model_path,
        nu,
        max_response_delay_ms,
        calibration_fraction,
        target_acceptance_rate,
    )


def _train_model_from_recordings(
    recordings: list[tuple[list[int], list[int]]],
    model_path: Path,
    nu: float,
    max_response_delay_ms: float,
    calibration_fraction: float,
    target_acceptance_rate: float,
) -> None:
    if not 0.0 <= calibration_fraction < 1.0:
        raise ValueError("calibration_fraction musi należeć do przedziału [0, 1).")

    if calibration_fraction == 0.0:
        calibration_count = 0
    else:
        calibration_count = max(
            2, int(np.ceil(len(recordings) * calibration_fraction))
        )
    training_count = len(recordings) - calibration_count
    if training_count < 2:
        raise ValueError(
            "Za mało pomiarów do treningu modelu."
        )

    training_recordings = recordings[:training_count]
    calibration_recordings = recordings[training_count:]
    training_features = make_feature_matrix(
        training_recordings, max_response_delay_ms
    )
    if calibration_count:
        calibration_features = make_feature_matrix(
            calibration_recordings, max_response_delay_ms
        )

    estimator = make_pipeline(
        StandardScaler(),
        OneClassSVM(kernel="rbf", nu=nu, gamma="scale"),
    )
    estimator.fit(training_features)

    if calibration_count:
        calibration_scores = estimator.decision_function(calibration_features)
        acceptance_threshold = float(
            np.quantile(calibration_scores, 1.0 - target_acceptance_rate)
        )
        calibration_predictions = calibration_scores >= acceptance_threshold
    else:
        acceptance_threshold = 0.0
        calibration_predictions = np.asarray([], dtype=bool)

    model_bundle: dict[str, Any] = {
        "estimator": estimator,
        "feature_names": FEATURE_NAMES,
        "sample_period_ms": SAMPLE_PERIOD_MS,
        "max_response_delay_ms": max_response_delay_ms,
        "nu": nu,
        "training_sample_count": training_count,
        "calibration_sample_count": calibration_count,
        "target_acceptance_rate": (
            target_acceptance_rate if calibration_count else None
        ),
        "acceptance_threshold": acceptance_threshold,
    }
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model_bundle, model_path)

    if calibration_count:
        print(
            f"Wytrenowano OneClassSVM na {training_count} pomiarach; "
            f"{calibration_count} późniejszych pomiarów użyto do kalibracji."
        )
    else:
        print(
            f"Wytrenowano OneClassSVM na {training_count} pomiarach "
            "bez zbioru kalibracyjnego."
        )
    print(
        f"Liczba cech odpowiedzi: {training_features.shape[1]} "
        f"({', '.join(FEATURE_NAMES)})."
    )
    if calibration_count:
        accepted_calibration = int(np.count_nonzero(calibration_predictions))
        print(
            f"Próg akceptacji: {acceptance_threshold:.6f}; "
            f"kalibracyjnie zaakceptowano {accepted_calibration}/"
            f"{calibration_count} pomiarów "
            f"(cel: {target_acceptance_rate:.0%})."
        )
    else:
        print(
            "Kalibracji nie wykonano; użyto natywnego progu OneClassSVM "
            f"({acceptance_threshold:.6f})."
        )
    print(f"Model zapisano do: {model_path}")
    print(
        "Kalibracja opisuje tylko te własne pomiary; nie mierzy "
        "prawdopodobieństwa zaakceptowania innej osoby."
    )


def train_dataset_size_experiment(
    dataset_path: Path = DEFAULT_DATASET,
    model_path: Path = DEFAULT_MODEL,
    dataset_sizes: tuple[int, ...] = EXPERIMENT_DATASET_SIZES,
    random_seed: int = EXPERIMENT_RANDOM_SEED,
) -> None:
    recordings = load_recordings(dataset_path)
    if not dataset_sizes:
        raise ValueError("Lista rozmiarów zbioru nie może być pusta.")
    if len(set(dataset_sizes)) != len(dataset_sizes):
        raise ValueError("Rozmiary zbioru muszą być unikalne.")
    if any(size < 4 or size > len(recordings) for size in dataset_sizes):
        raise ValueError(
            "Każdy rozmiar musi mieścić się w zakresie "
            f"4..{len(recordings)} pomiarów."
        )

    permutation = np.random.default_rng(random_seed).permutation(len(recordings))
    shuffled_recordings = [recordings[index] for index in permutation]

    for dataset_size in dataset_sizes:
        subset = shuffled_recordings[:dataset_size]
        experiment_model_path = (
            model_path.parent
            / "modele"
            / f"{model_path.stem}_{dataset_size}{model_path.suffix}"
        )
        print(
            f"\nEksperyment dla {dataset_size} pomiarów "
            f"(ziarno losowe: {random_seed}):"
        )
        _train_model_from_recordings(
            subset,
            experiment_model_path,
            NU,
            MAX_RESPONSE_DELAY_MS,
            CALIBRATION_FRACTION,
            TARGET_ACCEPTANCE_RATE,
        )


def load_model(model_path: Path = DEFAULT_MODEL) -> dict[str, Any]:
    model_bundle = joblib.load(model_path)
    if (
        not isinstance(model_bundle, dict)
        or "estimator" not in model_bundle
        or "acceptance_threshold" not in model_bundle
    ):
        raise ValueError(f"{model_path} nie zawiera obsługiwanego modelu.")
    return model_bundle


def predict_measurement(
    model_bundle: dict[str, Any],
    user_signal: list[int],
    reference_signal: list[int],
) -> tuple[bool, float]:
    features = extract_response_features(
        user_signal,
        reference_signal,
        model_bundle["max_response_delay_ms"],
    )
    feature_row = np.asarray([features], dtype=float)
    score = float(model_bundle["estimator"].decision_function(feature_row)[0])
    return score >= model_bundle["acceptance_threshold"], score


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Trenuje OneClassSVM albo tworzy modele do eksperymentu."
    )
    parser.add_argument(
        "--experiment-sizes",
        nargs="+",
        type=int,
        metavar="N",
        help=(
            "trenuj osobne modele dla podanych liczebności zbioru "
            f"(domyślnie: {' '.join(map(str, EXPERIMENT_DATASET_SIZES))})"
        ),
    )
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--seed", type=int, default=EXPERIMENT_RANDOM_SEED)
    args = parser.parse_args()

    if args.experiment_sizes is not None:
        train_dataset_size_experiment(
            args.dataset,
            args.model,
            tuple(args.experiment_sizes),
            args.seed,
        )
        return

    train_model(
        args.dataset,
        args.model,
        NU,
        MAX_RESPONSE_DELAY_MS,
        CALIBRATION_FRACTION,
        TARGET_ACCEPTANCE_RATE,
    )


if __name__ == "__main__":
    main()
