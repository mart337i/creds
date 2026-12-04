import os

default_profile = os.getenv("AWS_DEFAULT_PROFILE") or os.getenv("AWS_PROFILE") or "default"
