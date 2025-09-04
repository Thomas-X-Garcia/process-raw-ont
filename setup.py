#!/usr/bin/env python3
"""
Setup script for process-raw-ont
Author: Thomas X. Garcia, PhD, HCLD
"""

from setuptools import setup, find_packages
from pathlib import Path

# Read the README for long description
readme_path = Path(__file__).parent / "README.md"
long_description = readme_path.read_text() if readme_path.exists() else ""

setup(
    name="process-raw-ont",
    version="1.0.0",
    author="Thomas X. Garcia, PhD, HCLD",
    author_email="",
    description="Enterprise-grade Oxford Nanopore raw data processing pipeline",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/Thomas-X-Garcia/process-raw-ont",
    project_urls={
        "Bug Reports": "https://github.com/Thomas-X-Garcia/process-raw-ont/issues",
        "Source": "https://github.com/Thomas-X-Garcia/process-raw-ont",
        "Documentation": "https://github.com/Thomas-X-Garcia/process-raw-ont/wiki"
    },
    license="MIT",
    classifiers=[
        "Development Status :: 5 - Production/Stable",
        "Intended Audience :: Science/Research",
        "Intended Audience :: Healthcare Industry",
        "Topic :: Scientific/Engineering :: Bio-Informatics",
        "Topic :: Scientific/Engineering :: Medical Science Apps.",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Operating System :: POSIX :: Linux",
        "Operating System :: MacOS",
        "Environment :: Console",
    ],
    keywords="oxford nanopore ONT sequencing bioinformatics genomics clinical",
    python_requires=">=3.8",
    py_modules=["process-raw-ont"],
    install_requires=[
        # Core functionality uses only standard library
        # System dependencies must be installed separately:
        # - pigz, seqkit, samtools
    ],
    extras_require={
        "dev": [
            "pytest>=7.0.0",
            "pytest-cov>=4.0.0",
            "black>=23.0.0",
            "pylint>=2.17.0",
            "mypy>=1.0.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "process-raw-ont=process_raw_ont:main",
        ],
    },
)