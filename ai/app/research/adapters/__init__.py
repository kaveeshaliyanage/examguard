"""Adapters for licensed external research benchmarks."""

from .paws import PAWS_DATASET, PawsDataset, download_paws, load_paws

__all__ = ["PAWS_DATASET", "PawsDataset", "download_paws", "load_paws"]
