import numpy as np
import pytest
from fg_worker.vision.faces import DEFAULT_DETECTOR, DEFAULT_RECOGNIZER, FaceEngine, FaceGallery


def unit(index: int, dim: int = 8) -> np.ndarray:
    v = np.zeros(dim, dtype=np.float32)
    v[index] = 1.0
    return v


def blend(a: np.ndarray, b: np.ndarray, weight_b: float) -> np.ndarray:
    return (1 - weight_b) * a + weight_b * b


GALLERY = [(1, "Asha", [unit(0), blend(unit(0), unit(1), 0.1)]), (2, "Ravi", [unit(2)])]


def test_empty_gallery_never_matches():
    assert FaceGallery([]).match(unit(0)) is None
    assert len(FaceGallery([(1, "No samples", [])])) == 0


def test_matches_the_right_person_with_score():
    match = FaceGallery(GALLERY, threshold=0.5).match(blend(unit(2), unit(5), 0.1))
    assert match is not None and (match.person_id, match.name) == (2, "Ravi")
    assert match.score > 0.9


def test_best_sample_of_a_person_counts():
    # Close to Asha's second sample, far from her first.
    probe = blend(unit(0), unit(1), 0.1)
    match = FaceGallery(GALLERY, threshold=0.5).match(probe)
    assert match is not None and match.name == "Asha"


def test_unknown_face_below_threshold_is_not_matched():
    assert FaceGallery(GALLERY, threshold=0.5).match(unit(6)) is None


def test_ambiguous_between_two_people_is_not_matched():
    twins = [(1, "A", [unit(0)]), (2, "B", [blend(unit(0), unit(1), 0.02)])]
    assert FaceGallery(twins, threshold=0.5).match(blend(unit(0), unit(1), 0.01)) is None


def test_embedding_scale_does_not_matter():
    assert FaceGallery(GALLERY, threshold=0.5).match(unit(2) * 37.0) is not None


MODELS_PRESENT = DEFAULT_DETECTOR.exists() and DEFAULT_RECOGNIZER.exists()


def test_missing_models_give_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="Face model not found"):
        FaceEngine(tmp_path / "a.onnx", tmp_path / "b.onnx")


@pytest.mark.skipif(not MODELS_PRESENT, reason="face models not downloaded")
def test_real_engine_finds_no_face_in_blank_and_noise_frames():
    engine = FaceEngine()
    assert engine.detect(np.zeros((240, 320, 3), dtype=np.uint8)) == []
    noise = np.random.default_rng(0).integers(0, 255, (240, 320, 3), dtype=np.uint8)
    assert engine.detect(noise) == []
