"""Round-trip tests for the pixel data written by the DICOM redactor."""

from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pydicom
import pytest
from pydicom.data import get_testdata_file
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.encaps import encapsulate, encapsulate_extended
from pydicom.uid import (
    ExplicitVRLittleEndian,
    JPEG2000Lossless,
    MultiFrameSingleBitSecondaryCaptureImageStorage,
    RLELossless,
    SecondaryCaptureImageStorage,
    SegmentationStorage,
    UltrasoundImageStorage,
)

from presidio_image_redactor import DicomImageRedactorEngine, ImageAnalyzerEngine
from presidio_image_redactor.entities import ImageRecognizerResult


def _image(photometric="MONOCHROME2", bits=8):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = (
        MultiFrameSingleBitSecondaryCaptureImageStorage
        if bits == 1
        else SecondaryCaptureImageStorage
    )
    meta.MediaStorageSOPInstanceUID = pydicom.uid.generate_uid()
    ds = FileDataset(
        None, {}, file_meta=meta, preamble=bytes(128), is_implicit_VR=False
    )
    ds.SOPClassUID = meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.NumberOfFrames = 1
    ds.Rows = ds.Columns = 64
    ds.PhotometricInterpretation = photometric
    ds.SamplesPerPixel = 1 if photometric == "MONOCHROME2" else 3
    if ds.SamplesPerPixel == 3:
        ds.PlanarConfiguration = 0
    ds.BitsAllocated = ds.BitsStored = bits
    ds.HighBit = bits - 1
    ds.PixelRepresentation = 0
    return ds


def _redact_and_reload(ds, with_box=True):
    analyzer = Mock(spec=ImageAnalyzerEngine)
    # Start at (0, 0) and split a pair of pixels that share chroma in YBR_FULL_422.
    box = ImageRecognizerResult("PERSON", 0, 1, 1.0, 25, 25, 7, 8)
    analyzer.analyze.return_value = [box] if with_box else []
    result = DicomImageRedactorEngine(analyzer).redact(
        ds, padding_width=25, use_metadata=False
    )
    buffer = BytesIO()
    result.save_as(buffer)
    buffer.seek(0)
    saved = pydicom.dcmread(buffer)
    np.testing.assert_array_equal(saved.pixel_array, result.pixel_array)
    return saved


def test_when_rle_is_larger_than_raw_pixels_then_output_is_still_lossless():
    ds = _image()
    ramp = np.tile(np.arange(64, dtype=np.uint8), (64, 1))
    ds.PixelData = ramp.tobytes()
    ds.compress(RLELossless, encoding_plugin="pydicom")
    assert len(ds.PixelData) > ramp.nbytes

    result = _redact_and_reload(ds)

    assert result.file_meta.TransferSyntaxUID == RLELossless
    expected = ramp.copy()
    expected[:8, :7] = 63
    np.testing.assert_array_equal(result.pixel_array, expected)


def test_when_pixels_are_one_bit_then_output_is_packed():
    ds = _image(bits=1)
    pixels = np.zeros((64, 64), dtype=np.uint8)
    pixels[16:48, 16:48] = 1
    ds.PixelData = np.packbits(pixels, bitorder="little").tobytes()

    result = _redact_and_reload(ds)

    pixels[:8, :7] = 1
    assert result.BitsAllocated == 1
    assert len(result.PixelData) == 512
    np.testing.assert_array_equal(result.pixel_array, pixels)


@pytest.mark.parametrize("extended_offsets", [False, True])
@pytest.mark.parametrize("with_box", [False, True])
def test_one_bit_jpeg2000_is_saved_as_native_pixels(extended_offsets, with_box):
    ds = _image(bits=1)
    ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = SegmentationStorage
    ds.Modality = "SEG"
    ds.SegmentationType = "BINARY"
    ds.file_meta.TransferSyntaxUID = JPEG2000Lossless
    # A 32x32 square in the center of a 64x64 array of unsigned bytes (0 or 1).
    # opj_compress -i square.raw -o one_bit_square.j2k -F 64,64,1,1,u
    frame = Path(__file__).parent / "test_data" / "one_bit_square.j2k"
    frames = [frame.read_bytes()]
    if extended_offsets:
        ds.PixelData, ds.ExtendedOffsetTable, ds.ExtendedOffsetTableLengths = (
            encapsulate_extended(frames)
        )
    else:
        ds.PixelData = encapsulate(frames)
    ds["PixelData"].VR = "OB"
    ds["PixelData"].is_undefined_length = True
    ds.add_new(0x7FE00003, "UV", len(frames[0]))

    result = _redact_and_reload(ds, with_box)

    assert result.file_meta.TransferSyntaxUID == ExplicitVRLittleEndian
    assert not result["PixelData"].is_undefined_length
    assert result.BitsAllocated == 1
    assert len(result.PixelData) == 512
    assert "ExtendedOffsetTable" not in result
    assert "ExtendedOffsetTableLengths" not in result
    assert 0x7FE00003 not in result
    expected = np.zeros((64, 64), dtype=np.uint8)
    expected[16:48, 16:48] = 1
    if with_box:
        expected[:8, :7] = 1
    np.testing.assert_array_equal(result.pixel_array, expected)
    assert ds.file_meta.TransferSyntaxUID == JPEG2000Lossless
    assert ds.BitsAllocated == 1
    assert ds[0x7FE00003].value == len(frames[0])
    assert ("ExtendedOffsetTable" in ds) == extended_offsets


@pytest.mark.parametrize("extended_offsets", [False, True])
@pytest.mark.parametrize("with_box", [False, True])
def test_rle_ultrasound_keeps_planar_color_and_valid_offsets(
    extended_offsets, with_box
):
    ds = _image("YBR_FULL")
    ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = UltrasoundImageStorage
    ds.Modality = "US"
    pixels = np.tile(np.array([76, 254, 255], dtype=np.uint8), (64, 64, 1))
    pixels[-2:, ::2, 1] = 255
    ds.PixelData = pixels.tobytes()
    ds.compress(
        RLELossless, encoding_plugin="pydicom", encapsulate_ext=extended_offsets
    )
    ds.PlanarConfiguration = 1
    before = ds.pixel_array.copy()

    result = _redact_and_reload(ds, with_box)

    assert result.file_meta.TransferSyntaxUID == RLELossless
    assert result.PhotometricInterpretation == "YBR_FULL"
    assert result.PlanarConfiguration == 1
    assert "ExtendedOffsetTable" not in result
    assert "ExtendedOffsetTableLengths" not in result
    changed = np.any(result.pixel_array != before, axis=-1)
    expected = np.zeros((64, 64), dtype=bool)
    if with_box:
        expected[:8, :7] = True
    np.testing.assert_array_equal(changed, expected)
    assert ("ExtendedOffsetTable" in ds) == extended_offsets


@pytest.mark.parametrize("photometric", ["YBR_FULL", "YBR_FULL_422"])
@pytest.mark.parametrize("with_box", [False, True])
def test_when_image_is_ybr_then_unmasked_pixels_keep_their_color(photometric, with_box):
    ds = _image(photometric)
    # Two adjacent red pixels, with shared chroma in the subsampled encoding.
    pair = [76, 76, 85, 255] if photometric == "YBR_FULL_422" else [76, 85, 255] * 2
    ds.PixelData = bytes(pair) * (ds.Rows * ds.Columns // 2)
    before = ds.pixel_array.copy()

    result = _redact_and_reload(ds, with_box)

    assert result.PhotometricInterpretation == "YBR_FULL"
    assert result.file_meta.TransferSyntaxUID == ExplicitVRLittleEndian
    changed = np.any(result.pixel_array != before, axis=-1)
    expected = np.zeros((ds.Rows, ds.Columns), dtype=bool)
    if with_box:
        expected[:8, :7] = True
    np.testing.assert_array_equal(changed, expected)


@pytest.mark.parametrize(
    "filename, photometric",
    [
        ("SC_rgb_small_odd_jpeg.dcm", "YBR_FULL"),
        ("GDCMJ2K_TextGBR.dcm", "RGB"),
    ],
)
def test_when_reencoding_jpeg_as_rle_then_colors_are_preserved(filename, photometric):
    ds = pydicom.dcmread(get_testdata_file(filename, download=False))
    before = ds.pixel_array.copy()

    result = _redact_and_reload(ds, with_box=False)

    assert result.file_meta.TransferSyntaxUID == RLELossless
    assert result.PhotometricInterpretation == photometric
    np.testing.assert_array_equal(result.pixel_array, before)
