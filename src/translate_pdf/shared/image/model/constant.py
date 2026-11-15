LLM_IMAGE_PATCH_SIZE = 32
LLM_IMAGE_MAX_PATCHES = 30_000
LLM_IMAGE_MAX_DIMENSION = 8_000
LLM_IMAGE_OPENAI_MAX_DIMENSION = 65_500
# Leave room for base64 expansion under a 5 MB encoded-image limit.
LLM_IMAGE_MAX_BYTES = 3_500_000
LLM_IMAGE_OPENAI_MAX_BYTES = 15_000_000
LLM_IMAGE_OPENAI_MODEL_PREFIXES = ("gpt-", "chatgpt-", "o1", "o3", "o4")
LLM_IMAGE_JPEG_QUALITY = 90
LLM_IMAGE_JPEG_SUBSAMPLING = 0
LLM_IMAGE_PNG_COMPRESSION = 6
LLM_IMAGE_REDUCING_GAP = 3.0
LLM_IMAGE_BYTE_RESIZE_FACTOR = 0.9
PDF_POINTS_PER_INCH = 72
LLM_IMAGE_SETTINGS = {
    "version": 1,
    "patch_size": LLM_IMAGE_PATCH_SIZE,
    "max_patches": LLM_IMAGE_MAX_PATCHES,
    "max_dimension": LLM_IMAGE_MAX_DIMENSION,
    "max_bytes": LLM_IMAGE_MAX_BYTES,
    "openai_max_dimension": LLM_IMAGE_OPENAI_MAX_DIMENSION,
    "openai_max_bytes": LLM_IMAGE_OPENAI_MAX_BYTES,
    "openai_model_prefixes": LLM_IMAGE_OPENAI_MODEL_PREFIXES,
    "jpeg_quality": LLM_IMAGE_JPEG_QUALITY,
    "jpeg_subsampling": LLM_IMAGE_JPEG_SUBSAMPLING,
    "png_compression": LLM_IMAGE_PNG_COMPRESSION,
    "resampling": "lanczos",
    "reducing_gap": LLM_IMAGE_REDUCING_GAP,
    "byte_resize_factor": LLM_IMAGE_BYTE_RESIZE_FACTOR,
}
