"""Sweep paired synthetic emitter powers without training or writing model artifacts."""

from src.analytics.interference_classifier import extract_fft_features, get_classifier
from src.realistic_simulator.additional_radio import SensingRadio
from src.realistic_simulator.constants import InterferenceType
from src.realistic_simulator.environment import InterferenceSource, Point, create_office_environment


def main():
    radio, model = SensingRadio(), get_classifier()
    env, ap, source = create_office_environment(), Point(20, 15), Point(23, 15)
    for label, kind, width in [("bluetooth", InterferenceType.BLUETOOTH, 2), ("zigbee", InterferenceType.ZIGBEE, 3)]:
        for delta in (-20, -10, 0, 10):
            env.interference_sources[:] = [
                InterferenceSource("wifi", InterferenceType.NEIGHBOR_AP, source, 2437, 20, 14, 1),
                InterferenceSource(label, kind, source, 2437, width, 14 + delta, 1),
            ]
            hits = 0
            for i in range(60):
                snap = radio.perform_fft_sweep(6, 20, env, ap, sim_time_s=i * 0.5, seed=7000 + i)
                prediction = model.predict_detailed(extract_fft_features(snap))
                hits += int(not prediction.abstained and label in prediction.active_labels)
            print(label, delta, hits, "/60")


if __name__ == "__main__":
    main()
