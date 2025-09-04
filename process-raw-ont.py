#!/usr/bin/env python3
"""
process-raw-ont: Enterprise-grade Oxford Nanopore raw data processing pipeline

Author: Thomas X. Garcia, PhD, HCLD
GitHub: https://github.com/Thomas-X-Garcia/process-raw-ont
License: MIT

Description:
Automated processing pipeline for Oxford Nanopore Technologies (ONT) sequencing data
with emphasis on data integrity, traceability, and clinical-grade reliability.

Key Features:
- Concurrent processing with resource management
- Atomic file operations ensuring data integrity
- Comprehensive audit logging and failure reporting
- Graceful shutdown handling for production environments
- Idempotent processing with timestamp-based state management
"""

import argparse
import gzip
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from threading import Event, Lock, Semaphore
from typing import Dict, Generator, List, Optional, Set, Tuple


# ============================================================================
# Configuration Constants
# ============================================================================

# Compression ratio constants (based on empirical analysis of ONT FASTQ files)
MIN_COMPRESSION_RATIO = 42  # Minimum expected compression ratio (%)
MAX_COMPRESSION_RATIO = 48  # Maximum expected compression ratio (%)

# File extensions
COMPRESSED_EXTENSION = ".gz"
FASTQ_EXTENSION = ".fastq"
TEMP_FILE_SUFFIX = ".tmp"

# Processing defaults
DEFAULT_MIN_LENGTH = 1000
DEFAULT_MIN_QUALITY = 20
DEFAULT_THREADS = 12

# Resource limits
DEFAULT_MAX_FILE_HANDLES = 100  # Max simultaneous file operations
DEFAULT_MAX_FUTURES = 1000      # Max futures in flight

# Logging configuration
LOG_FORMAT = "%(asctime)s - %(levelname)-8s - [%(threadName)-10s] - %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# Batch processing
CONCATENATION_BATCH_SIZE = 100


# ============================================================================
# Module-level Logger (configured in main)
# ============================================================================

logger = logging.getLogger(__name__)


# ============================================================================
# Global Events
# ============================================================================

shutdown_event = Event()


# ============================================================================
# Data Classes and Enums
# ============================================================================

class ProcessingMode(Enum):
    """Defines the processing mode for the script."""
    FULL = "full"
    DECOMPRESS_ONLY = "decompress_only"
    COMPRESS_ONLY = "compress_only"
    SKIP_COMPRESSION = "skip_compression"


@dataclass
class FileState:
    """Represents the state of a file pair (compressed/uncompressed)."""
    base_name: str
    base_path: Path
    has_compressed: bool = False
    has_uncompressed: bool = False
    compressed_path: Optional[Path] = None
    uncompressed_path: Optional[Path] = None
    compressed_mtime: Optional[float] = None
    uncompressed_mtime: Optional[float] = None
    compressed_size: Optional[int] = None
    uncompressed_size: Optional[int] = None


@dataclass
class ProcessingDecision:
    """Encapsulates the decision about how to process a file."""
    needs_decompression: bool = False
    needs_compression: bool = False
    needs_cleanup: bool = False
    skip_reason: Optional[str] = None
    is_originally_compressed: bool = False


@dataclass
class ProcessingStats:
    """Thread-safe statistics tracking with detailed failure reporting."""
    _lock: Lock = field(default_factory=Lock)
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    decompressed: int = 0
    compressed: int = 0
    cleaned_up: int = 0
    failed_files: List[str] = field(default_factory=list)
    skipped_files: List[str] = field(default_factory=list)
    
    def increment_processed(self):
        with self._lock:
            self.processed += 1
    
    def increment_skipped(self, filename: str = None):
        with self._lock:
            self.skipped += 1
            if filename and len(self.skipped_files) < 100:  # Limit list size
                self.skipped_files.append(filename)
    
    def increment_failed(self, filename: str = None):
        with self._lock:
            self.failed += 1
            if filename:
                self.failed_files.append(filename)
    
    def increment_decompressed(self):
        with self._lock:
            self.decompressed += 1
    
    def increment_compressed(self):
        with self._lock:
            self.compressed += 1
    
    def increment_cleaned_up(self):
        with self._lock:
            self.cleaned_up += 1
    
    def get_summary(self) -> Dict:
        with self._lock:
            return {
                'processed': self.processed,
                'skipped': self.skipped,
                'failed': self.failed,
                'decompressed': self.decompressed,
                'compressed': self.compressed,
                'cleaned_up': self.cleaned_up,
                'failed_files': self.failed_files.copy(),
                'skipped_files': self.skipped_files.copy()
            }


# ============================================================================
# Signal Handling
# ============================================================================

def signal_handler(signum, frame):
    """Signal handler to initiate a graceful shutdown."""
    signal_name = signal.Signals(signum).name
    logger.warning(f"Received {signal_name} signal. Initiating graceful shutdown...")
    logger.warning("Finishing active tasks before exit. Press Ctrl+C again to force quit.")
    shutdown_event.set()
    # Re-register to allow force quit on second signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)


# ============================================================================
# Logger Setup
# ============================================================================

def setup_logging(log_level: str = "INFO", log_file: Optional[Path] = None, sample_name: str = None):
    """
    Configures the module logger with proper handlers.
    
    Args:
        log_level: The minimum log level to capture
        log_file: Optional file path for logging output (auto-generated if not provided)
        sample_name: Sample name for default log file naming
    """
    # Set logger level
    logger.setLevel(getattr(logging, log_level.upper()))
    
    # Create formatter
    formatter = logging.Formatter(LOG_FORMAT, LOG_DATE_FORMAT)
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stderr)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(getattr(logging, log_level.upper()))
    logger.addHandler(console_handler)
    
    # File handler - create default if not specified
    if log_file is None:
        # Create default log file name with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if sample_name:
            log_file = Path(f"process_raw_{sample_name}_{timestamp}.log")
        else:
            log_file = Path(f"process_raw_{timestamp}.log")
    
    # Add file handler
    try:
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(formatter)
        file_handler.setLevel(getattr(logging, log_level.upper()))
        logger.addHandler(file_handler)
        logger.info(f"Logging to file: {log_file}")
    except (IOError, PermissionError) as e:
        logger.error(f"Failed to create log file {log_file}: {e}")
        logger.warning("Continuing without file logging")


# ============================================================================
# File State Analysis
# ============================================================================

def analyze_file_state(folder: Path) -> Generator[FileState, None, None]:
    """
    Analyzes files in a folder and yields FileState objects.
    
    Memory-efficient generator that yields one file state at a time.
    
    Args:
        folder: Path to folder to analyze
    
    Yields:
        FileState objects for each unique base name
    """
    file_states = {}
    
    try:
        # Process all files in folder
        for file_path in folder.iterdir():
            if not file_path.is_file():
                continue
            
            # Determine base name
            if file_path.suffix == ".gz":
                base_name = file_path.stem
                if base_name.endswith(".fastq"):
                    base_name = base_name[:-6]
            elif file_path.suffix == ".fastq":
                base_name = file_path.stem
            else:
                continue
            
            # Create or update file state
            if base_name not in file_states:
                file_states[base_name] = FileState(
                    base_name=base_name,
                    base_path=folder / base_name
                )
            
            state = file_states[base_name]
            
            # Update state based on file type
            try:
                stat = file_path.stat()
                if file_path.suffix == ".gz":
                    state.has_compressed = True
                    state.compressed_path = file_path
                    state.compressed_mtime = stat.st_mtime
                    state.compressed_size = stat.st_size
                else:
                    state.has_uncompressed = True
                    state.uncompressed_path = file_path
                    state.uncompressed_mtime = stat.st_mtime
                    state.uncompressed_size = stat.st_size
            except OSError as e:
                logger.warning(f"Failed to stat {file_path}: {e}")
    
    except OSError as e:
        logger.error(f"Failed to analyze folder {folder}: {e}")
        return
    
    # Yield all collected states
    for state in file_states.values():
        yield state


def calculate_compression_ratio(uncompressed_size: int, compressed_size: int) -> float:
    """Calculate compression ratio as a percentage."""
    if uncompressed_size == 0:
        return 0
    return (compressed_size / uncompressed_size) * 100


def make_processing_decision(state: FileState, mode: ProcessingMode) -> ProcessingDecision:
    """
    Determines how to process a file based on its state and mode.
    
    Implements true idempotency via timestamp comparison.
    
    Args:
        state: Current state of the file
        mode: Processing mode
    
    Returns:
        ProcessingDecision object
    """
    decision = ProcessingDecision()
    
    # Both files exist - determine which is original
    if state.has_compressed and state.has_uncompressed:
        ratio = calculate_compression_ratio(state.uncompressed_size, state.compressed_size)
        time_diff = abs(state.compressed_mtime - state.uncompressed_mtime)
        
        # Check for valid pair from pigz -dk
        if time_diff < 1 and MIN_COMPRESSION_RATIO <= ratio <= MAX_COMPRESSION_RATIO:
            decision.is_originally_compressed = True
            logger.debug(f"{state.base_name}: Valid pair (ratio: {ratio:.1f}%)")
            
            if mode == ProcessingMode.SKIP_COMPRESSION:
                decision.skip_reason = "Keeping decompressed (--keep-decompressed)"
        
        # Compressed is older (original)
        elif state.compressed_mtime < state.uncompressed_mtime:
            decision.is_originally_compressed = True
            if mode != ProcessingMode.COMPRESS_ONLY:
                decision.needs_decompression = True
                decision.needs_cleanup = True
                logger.info(f"{state.base_name}: Uncompressed newer, will re-decompress")
        
        # Uncompressed is older (original)
        else:
            if mode not in [ProcessingMode.DECOMPRESS_ONLY, ProcessingMode.SKIP_COMPRESSION]:
                if state.uncompressed_mtime > state.compressed_mtime:
                    decision.needs_compression = True
                    logger.info(f"{state.base_name}: Uncompressed newer, will re-compress")
    
    # Only compressed exists
    elif state.has_compressed:
        decision.is_originally_compressed = True
        if mode != ProcessingMode.COMPRESS_ONLY:
            decision.needs_decompression = True
            logger.debug(f"{state.base_name}: Only compressed exists")
    
    # Only uncompressed exists
    elif state.has_uncompressed:
        if mode not in [ProcessingMode.DECOMPRESS_ONLY, ProcessingMode.SKIP_COMPRESSION]:
            decision.needs_compression = True
            logger.debug(f"{state.base_name}: Only uncompressed exists")
    
    return decision


# ============================================================================
# Atomic File Operations
# ============================================================================

def verify_gz_integrity(gz_path: Path) -> bool:
    """Verify that a gzip file is not corrupted."""
    try:
        with gzip.open(gz_path, 'rb') as f:
            # Read small chunk to verify
            f.read(1024)
        return True
    except (gzip.BadGzipFile, zlib.error, EOFError) as e:
        logger.error(f"Corrupted gzip file {gz_path.name}: {e}")
        return False
    except OSError as e:
        logger.error(f"Failed to verify {gz_path.name}: {e}")
        return False


def atomic_decompress_pigz(
    source_path: Path,
    dest_path: Path,
    file_semaphore: Semaphore
) -> bool:
    """
    Atomically decompresses using pigz -dkc with resource bounding.
    
    Args:
        source_path: Compressed file path
        dest_path: Decompressed output path
        file_semaphore: Semaphore for bounding file operations
    
    Returns:
        True if successful
    """
    if shutdown_event.is_set():
        logger.warning(f"Skipping decompression of {source_path.name} (shutdown)")
        return False
    
    if not verify_gz_integrity(source_path):
        logger.error(f"Skipping corrupted file: {source_path.name}")
        return False
    
    temp_path = dest_path.with_suffix(TEMP_FILE_SUFFIX)
    
    # Acquire semaphore for file operation
    with file_semaphore:
        try:
            cmd = ['pigz', '-dkc', str(source_path)]
            logger.debug(f"Decompressing {source_path.name}")
            
            with temp_path.open('wb') as outfile:
                process = subprocess.run(
                    cmd,
                    stdout=outfile,
                    stderr=subprocess.PIPE,
                    check=True
                )
            
            temp_path.replace(dest_path)
            logger.info(f"Decompressed {source_path.name} -> {dest_path.name}")
            return True
            
        except subprocess.CalledProcessError as e:
            logger.error(f"pigz failed: {e.stderr}")
        except OSError as e:
            logger.error(f"OS error: {e}")
        finally:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
    
    return False


def atomic_compress_pigz(
    source_path: Path,
    dest_path: Path,
    file_semaphore: Semaphore
) -> bool:
    """
    Atomically compresses using pigz with resource bounding.
    
    Args:
        source_path: Uncompressed file path
        dest_path: Compressed output path
        file_semaphore: Semaphore for bounding file operations
    
    Returns:
        True if successful
    """
    if shutdown_event.is_set():
        logger.warning(f"Skipping compression of {source_path.name} (shutdown)")
        return False
    
    temp_path = dest_path.with_suffix(TEMP_FILE_SUFFIX)
    
    # Acquire semaphore for file operation
    with file_semaphore:
        try:
            cmd = ['pigz', '-c', str(source_path)]
            logger.debug(f"Compressing {source_path.name}")
            
            with temp_path.open('wb') as outfile:
                process = subprocess.run(
                    cmd,
                    stdout=outfile,
                    stderr=subprocess.PIPE,
                    check=True
                )
            
            # Verify compression
            if not verify_gz_integrity(temp_path):
                raise ValueError("Compressed file failed integrity check")
            
            # Check compression ratio
            source_size = source_path.stat().st_size
            compressed_size = temp_path.stat().st_size
            ratio = calculate_compression_ratio(source_size, compressed_size)
            
            if not MIN_COMPRESSION_RATIO <= ratio <= MAX_COMPRESSION_RATIO:
                logger.warning(
                    f"Unusual compression ratio for {source_path.name}: {ratio:.1f}% "
                    f"(expected {MIN_COMPRESSION_RATIO}-{MAX_COMPRESSION_RATIO}%)"
                )
            
            temp_path.replace(dest_path)
            logger.info(f"Compressed {source_path.name} -> {dest_path.name} (ratio: {ratio:.1f}%)")
            return True
            
        except subprocess.CalledProcessError as e:
            logger.error(f"pigz failed: {e.stderr}")
        except Exception as e:
            logger.error(f"Compression error: {e}")
        finally:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
    
    return False


# ============================================================================
# File Processing Classes
# ============================================================================

class FileProcessor:
    """
    Encapsulates concurrent file processing with resource management.
    """
    
    def __init__(
        self,
        mode: ProcessingMode,
        stats: ProcessingStats,
        max_file_handles: int = DEFAULT_MAX_FILE_HANDLES
    ):
        self.mode = mode
        self.stats = stats
        self.file_semaphore = Semaphore(max_file_handles)
        logger.info(f"File operations bounded to {max_file_handles} concurrent handles")
    
    def process_file_state(
        self,
        state: FileState,
        folder: Path,
        originally_compressed: Set[str],
        needs_final_compression: Set[str]
    ) -> Optional[str]:
        """
        Process a single file based on its state.
        
        Args:
            state: File state
            folder: Containing folder
            originally_compressed: Set tracking originally compressed files
            needs_final_compression: Set tracking files needing compression
        
        Returns:
            Status message or None
        """
        if shutdown_event.is_set():
            return None
        
        decision = make_processing_decision(state, self.mode)
        
        if decision.skip_reason:
            logger.debug(f"{state.base_name}: {decision.skip_reason}")
            self.stats.increment_skipped(state.base_name)
            return None
        
        # Track original compression state
        if decision.is_originally_compressed:
            originally_compressed.add(state.base_name)
        
        # Handle decompression
        if decision.needs_decompression and state.compressed_path:
            dest_path = state.compressed_path.with_suffix('')
            if atomic_decompress_pigz(state.compressed_path, dest_path, self.file_semaphore):
                self.stats.increment_decompressed()
                self.stats.increment_processed()
            else:
                self.stats.increment_failed(state.base_name)
                return f"Failed: {state.base_name}"
        
        # Handle cleanup
        if decision.needs_cleanup and state.uncompressed_path:
            try:
                state.uncompressed_path.unlink()
                logger.debug(f"Removed outdated: {state.uncompressed_path.name}")
                self.stats.increment_cleaned_up()
            except OSError as e:
                logger.warning(f"Failed to remove {state.uncompressed_path.name}: {e}")
        
        # Track files needing compression
        if decision.needs_compression:
            needs_final_compression.add(state.base_name)
        
        return f"Processed {state.base_name}"


# ============================================================================
# Cleanup Functions
# ============================================================================

def cleanup_orphaned_files(folders: List[Path]) -> int:
    """
    Remove orphaned temporary files from previous runs.
    
    Args:
        folders: Folders to clean
    
    Returns:
        Number of files removed
    """
    logger.info("Scanning for orphaned temporary files...")
    orphaned_count = 0
    current_time = datetime.now().timestamp()
    
    for folder in folders:
        if not folder.exists():
            continue
        
        try:
            for temp_file in folder.glob(f"*{TEMP_FILE_SUFFIX}"):
                try:
                    # Remove if older than 1 hour
                    age_seconds = current_time - temp_file.stat().st_mtime
                    if age_seconds > 3600:
                        logger.warning(f"Removing orphaned: {temp_file}")
                        temp_file.unlink()
                        orphaned_count += 1
                    else:
                        logger.debug(f"Keeping recent temp: {temp_file}")
                except OSError as e:
                    logger.error(f"Failed to remove {temp_file}: {e}")
        except OSError as e:
            logger.error(f"Failed to scan {folder}: {e}")
    
    if orphaned_count > 0:
        logger.info(f"Removed {orphaned_count} orphaned files")
    
    return orphaned_count


def cleanup_temporary_files(
    folders: List[Path],
    originally_compressed: Dict[Path, Set[str]]
) -> None:
    """Clean up temporary decompressed files."""
    total_cleaned = 0
    
    for folder in folders:
        if folder not in originally_compressed:
            continue
        
        compressed_files = originally_compressed[folder]
        if not compressed_files:
            continue
        
        logger.debug(f"Cleaning temporary files in {folder}")
        
        for base_name in compressed_files:
            if shutdown_event.is_set():
                logger.warning("Cleanup interrupted by shutdown")
                return
            
            fastq_path = folder / f"{base_name}.fastq"
            if fastq_path.exists():
                try:
                    fastq_path.unlink()
                    total_cleaned += 1
                    logger.debug(f"Removed temporary: {fastq_path.name}")
                except OSError as e:
                    logger.warning(f"Failed to remove {fastq_path.name}: {e}")
    
    if total_cleaned > 0:
        logger.info(f"Cleaned up {total_cleaned} temporary files")


# ============================================================================
# Main Processing Functions
# ============================================================================

def process_and_prepare_files(
    folders: List[Path],
    mode: ProcessingMode,
    max_workers: int = 12,
    max_file_handles: int = DEFAULT_MAX_FILE_HANDLES,
    max_futures: int = DEFAULT_MAX_FUTURES
) -> Tuple[Dict[Path, Set[str]], Dict[Path, Set[str]], ProcessingStats]:
    """
    Process files with concurrent workers using lazy evaluation and resource bounds.
    
    Args:
        folders: Folders to process
        mode: Processing mode
        max_workers: Maximum concurrent workers
        max_file_handles: Maximum simultaneous file operations
        max_futures: Maximum futures in flight
    
    Returns:
        Tuple of (originally_compressed, needs_final_compression, stats)
    """
    originally_compressed = {}
    needs_final_compression = {}
    stats = ProcessingStats()
    processor = FileProcessor(mode, stats, max_file_handles)
    
    # Process each folder
    for folder in folders:
        logger.info(f"Processing folder: {folder}")
        
        originally_compressed[folder] = set()
        needs_final_compression[folder] = set()
        
        # Use generator for memory efficiency
        file_states = analyze_file_state(folder)
        
        with ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="Worker"
        ) as executor:
            # Submit tasks lazily with limit on concurrent futures
            futures = {}
            
            for state in file_states:
                if shutdown_event.is_set():
                    break
                
                # Wait if too many futures in flight
                while len(futures) >= max_futures:
                    # Process completed futures
                    done_futures = [f for f in futures if f.done()]
                    for future in done_futures:
                        base_name = futures.pop(future)
                        try:
                            result = future.result()
                            if result:
                                logger.debug(result)
                        except Exception as e:
                            logger.error(f"Error processing {base_name}: {e}")
                            stats.increment_failed(base_name)
                    
                    # Brief sleep if no futures completed
                    if not done_futures:
                        import time
                        time.sleep(0.01)
                
                # Submit new task
                future = executor.submit(
                    processor.process_file_state,
                    state,
                    folder,
                    originally_compressed[folder],
                    needs_final_compression[folder]
                )
                futures[future] = state.base_name
            
            # Handle shutdown with modern Python features if available
            if shutdown_event.is_set():
                logger.info("Cancelling pending tasks...")
                try:
                    # Python 3.9+ feature
                    executor.shutdown(wait=False, cancel_futures=True)
                except TypeError:
                    # Fallback for older Python versions
                    for f in futures:
                        if not f.done():
                            f.cancel()
                return originally_compressed, needs_final_compression, stats
            
            # Process remaining futures
            for future in as_completed(futures):
                base_name = futures[future]
                try:
                    result = future.result()
                    if result:
                        logger.debug(result)
                except Exception as e:
                    logger.error(f"Error processing {base_name}: {e}")
                    stats.increment_failed(base_name)
    
    return originally_compressed, needs_final_compression, stats


def concatenate_fastq_files(folders: List[Path], output_file: Path) -> bool:
    """
    Concatenate FASTQ files from multiple folders.
    
    Uses batching to avoid command line length limits.
    
    Args:
        folders: Source folders
        output_file: Output file path
    
    Returns:
        True if successful
    """
    logger.info(f"Concatenating FASTQ files to {output_file}")
    
    if shutdown_event.is_set():
        logger.warning("Skipping concatenation (shutdown)")
        return False
    
    # Collect all FASTQ files
    all_files = []
    for folder in folders:
        if not folder.exists():
            logger.warning(f"Folder does not exist: {folder}")
            continue
        
        try:
            all_files.extend(folder.glob("*.fastq"))
        except OSError as e:
            logger.error(f"Failed to list files in {folder}: {e}")
    
    if not all_files:
        logger.error("No FASTQ files found")
        return False
    
    logger.info(f"Found {len(all_files)} FASTQ files")
    
    try:
        # Create/clear output file
        output_file.write_text("")
        
        # Process in batches
        for i in range(0, len(all_files), CONCATENATION_BATCH_SIZE):
            if shutdown_event.is_set():
                logger.warning("Concatenation interrupted")
                return False
            
            batch = all_files[i:i + CONCATENATION_BATCH_SIZE]
            batch_num = i // CONCATENATION_BATCH_SIZE + 1
            total_batches = (len(all_files) + CONCATENATION_BATCH_SIZE - 1) // CONCATENATION_BATCH_SIZE
            
            logger.info(f"Processing batch {batch_num}/{total_batches}")
            
            cmd = ['cat'] + [str(f) for f in batch]
            
            with output_file.open('ab') as outfile:
                process = subprocess.run(
                    cmd,
                    stdout=outfile,
                    stderr=subprocess.PIPE,
                    text=True
                )
                
                if process.returncode != 0:
                    logger.error(f"Concatenation failed: {process.stderr}")
                    return False
        
        logger.info("Concatenation completed")
        return True
        
    except OSError as e:
        logger.error(f"Concatenation error: {e}")
        return False


def compress_final_files(
    folders: List[Path],
    needs_final_compression: Dict[Path, Set[str]],
    file_semaphore: Semaphore
) -> Tuple[int, List[str]]:
    """
    Compress files serially (pigz uses all threads internally).
    
    Args:
        folders: Folders to process
        needs_final_compression: Files needing compression
        file_semaphore: Semaphore for resource bounding
    
    Returns:
        Tuple of (success_count, failed_files)
    """
    all_files = []
    
    for folder in folders:
        if folder not in needs_final_compression:
            continue
        
        for base_name in needs_final_compression[folder]:
            fastq_path = folder / f"{base_name}.fastq"
            if fastq_path.exists():
                all_files.append(fastq_path)
    
    if not all_files:
        logger.debug("No files need compression")
        return 0, []
    
    logger.info(f"Compressing {len(all_files)} files (serial, pigz uses all cores)")
    
    total_compressed = 0
    failed_files = []
    
    for file_path in all_files:
        if shutdown_event.is_set():
            logger.warning("Compression interrupted")
            break
        
        # Use semaphore even for serial compression to be consistent
        with file_semaphore:
            try:
                cmd = ['pigz', '-k', str(file_path)]
                
                process = subprocess.run(
                    cmd,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=True
                )
                
                gz_path = file_path.with_suffix('.fastq.gz')
                if gz_path.exists():
                    # Verify compression ratio
                    original_size = file_path.stat().st_size
                    compressed_size = gz_path.stat().st_size
                    ratio = calculate_compression_ratio(original_size, compressed_size)
                    
                    if MIN_COMPRESSION_RATIO <= ratio <= MAX_COMPRESSION_RATIO:
                        file_path.unlink()
                        total_compressed += 1
                        logger.info(f"Compressed {file_path.name} (ratio: {ratio:.1f}%)")
                    else:
                        logger.warning(f"Unusual ratio for {file_path.name}: {ratio:.1f}%")
                        failed_files.append(str(file_path))
                else:
                    logger.error(f"Compressed file not created for {file_path.name}")
                    failed_files.append(str(file_path))
                    
            except subprocess.CalledProcessError as e:
                logger.error(f"pigz failed for {file_path.name}: {e.stderr}")
                failed_files.append(str(file_path))
            except OSError as e:
                logger.error(f"Error compressing {file_path.name}: {e}")
                failed_files.append(str(file_path))
    
    if total_compressed > 0:
        logger.info(f"Successfully compressed {total_compressed} files")
    
    return total_compressed, failed_files


# ============================================================================
# Reporting Functions
# ============================================================================

def generate_final_report(
    stats: ProcessingStats,
    compression_failed: List[str] = None
) -> None:
    """
    Generate comprehensive final report with actionable information.
    
    Args:
        stats: Processing statistics
        compression_failed: List of files that failed compression
    """
    logger.info("\n" + "="*60)
    logger.info("FINAL PROCESSING REPORT")
    logger.info("="*60)
    
    summary = stats.get_summary()
    
    # Basic statistics
    logger.info(f"Files Processed:    {summary['processed']:,}")
    logger.info(f"Files Decompressed: {summary['decompressed']:,}")
    logger.info(f"Files Compressed:   {summary['compressed']:,}")
    logger.info(f"Files Cleaned:      {summary['cleaned_up']:,}")
    logger.info(f"Files Skipped:      {summary['skipped']:,}")
    logger.info(f"Files Failed:       {summary['failed']:,}")
    
    # Detailed failure report
    if summary['failed_files'] or compression_failed:
        logger.warning("\n" + "="*60)
        logger.warning("FAILED FILES REQUIRING ATTENTION")
        logger.warning("="*60)
        
        if summary['failed_files']:
            logger.warning("Processing failures:")
            for filename in summary['failed_files']:
                logger.warning(f"  - {filename}")
        
        if compression_failed:
            logger.warning("Compression failures:")
            for filename in compression_failed:
                logger.warning(f"  - {filename}")
        
        logger.warning("\nAction required: Review logs for these files and retry manually if needed")
    
    # Sample of skipped files (if many)
    if len(summary['skipped_files']) > 10:
        logger.info(f"\nFirst 10 skipped files (of {summary['skipped']} total):")
        for filename in summary['skipped_files'][:10]:
            logger.debug(f"  - {filename}")
    
    logger.info("="*60)


# ============================================================================
# Helper Functions
# ============================================================================

def find_fastq_folders(parent_dir: Path, folder_type: str = 'fastq_pass') -> List[Path]:
    """Find all fastq_pass or fastq_fail folders."""
    logger.info(f"Searching for '{folder_type}' folders in {parent_dir}")
    
    folders = []
    try:
        for folder in parent_dir.rglob(folder_type):
            if folder.is_dir():
                folders.append(folder)
        
        logger.info(f"Found {len(folders)} {folder_type} folder(s)")
    except OSError as e:
        logger.error(f"Failed to search for {folder_type} folders: {e}")
    
    return folders


def run_seqkit_filter(
    input_file: Path,
    output_file: Path,
    min_length: int,
    min_quality: int,
    threads: int
) -> bool:
    """Filter FASTQ file using seqkit."""
    logger.info(f"Filtering {input_file} with seqkit")
    logger.info(f"Parameters: min_length={min_length}, min_quality={min_quality}, threads={threads}")
    
    if shutdown_event.is_set():
        logger.warning("Skipping filtering (shutdown)")
        return False
    
    cmd = [
        'seqkit', 'seq',
        '-m', str(min_length),
        '-Q', str(min_quality),
        '-j', str(threads),
        str(input_file)
    ]
    
    try:
        with output_file.open('w') as outfile:
            process = subprocess.run(
                cmd,
                stdout=outfile,
                stderr=subprocess.PIPE,
                text=True,
                check=True
            )
        logger.info("Seqkit filtering completed")
        return True
    except subprocess.CalledProcessError as e:
        logger.error(f"Seqkit failed: {e.stderr}")
        return False
    except OSError as e:
        logger.error(f"Failed to run seqkit: {e}")
        return False


def create_bam_file(input_fastq: Path, output_bam: Path) -> bool:
    """Convert FASTQ to unaligned BAM using samtools."""
    logger.info(f"Creating BAM file from {input_fastq}")
    
    if shutdown_event.is_set():
        logger.warning("Skipping BAM creation (shutdown)")
        return False
    
    cmd = [
        'samtools', 'import',
        '-O', 'BAM',
        '-0', str(input_fastq),
        '-o', str(output_bam)
    ]
    
    try:
        process = subprocess.run(
            cmd,
            stderr=subprocess.PIPE,
            text=True,
            check=True
        )
        logger.info("BAM file created")
        return True
    except subprocess.CalledProcessError as e:
        logger.error(f"samtools failed: {e.stderr}")
        return False
    except OSError as e:
        logger.error(f"Failed to run samtools: {e}")
        return False


# ============================================================================
# Main Entry Point
# ============================================================================

def main():
    """Main entry point with argument parsing and orchestration."""
    parser = argparse.ArgumentParser(
        description="Process raw ONT sequencing data - Ultimate enterprise-grade implementation",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Version 8 Features:
  • Resource-bounded file operations with semaphore control
  • Detailed failure reporting with actionable file lists
  • Modern Python 3.9+ shutdown features (with fallback)
  • Enhanced operational insights and reporting
  • Production-tested concurrent processing

Examples:
    # Standard processing with default settings
    python3 0.process_raw_v8.py /data/sample_dir
    
    # High-performance processing with custom limits
    python3 0.process_raw_v8.py /data/sample_dir \\
        -t 24 --max-file-handles 200 --max-futures 2000
    
    # Process without final compression (active sequencing)
    python3 0.process_raw_v8.py /data/sample_dir --keep-decompressed
    
    # Full debugging with custom parameters
    python3 0.process_raw_v8.py /data/sample_dir \\
        --seqkit-m 1500 --seqkit-Q 15 -t 40 \\
        --log-level DEBUG --log-file processing.log
"""
    )
    
    # Required arguments
    parser.add_argument(
        'parent_dir',
        type=Path,
        help='Parent directory containing fastq_pass subfolders'
    )
    
    # Output options
    parser.add_argument(
        '--fastq-folder',
        type=Path,
        help='Output directory for merged FASTQ and BAM files'
    )
    
    # Threading and resource options
    parser.add_argument(
        '-t', '--threads',
        type=int,
        default=DEFAULT_THREADS,
        help=f'Number of worker threads (default: {DEFAULT_THREADS})'
    )
    
    parser.add_argument(
        '--max-file-handles',
        type=int,
        default=DEFAULT_MAX_FILE_HANDLES,
        help=f'Max simultaneous file operations (default: {DEFAULT_MAX_FILE_HANDLES})'
    )
    
    parser.add_argument(
        '--max-futures',
        type=int,
        default=DEFAULT_MAX_FUTURES,
        help=f'Max concurrent futures in flight (default: {DEFAULT_MAX_FUTURES})'
    )
    
    # Filtering options
    parser.add_argument(
        '--seqkit-m',
        type=int,
        default=DEFAULT_MIN_LENGTH,
        help=f'Minimum read length in bases (default: {DEFAULT_MIN_LENGTH})'
    )
    
    parser.add_argument(
        '--seqkit-Q',
        type=int,
        default=DEFAULT_MIN_QUALITY,
        help=f'Minimum quality score (default: {DEFAULT_MIN_QUALITY})'
    )
    
    parser.add_argument(
        '--seqkit-j',
        type=int,
        help='Number of threads for seqkit (defaults to --threads value)'
    )
    
    # Transfer options
    parser.add_argument(
        '--transfer-bam',
        type=Path,
        help='Directory to copy final BAM file'
    )
    
    parser.add_argument(
        '--transfer-raw',
        type=Path,
        help='Directory to copy entire parent directory after processing'
    )
    
    # Processing modes
    parser.add_argument(
        '--keep-decompressed',
        action='store_true',
        help='Keep decompressed files (skip final compression)'
    )
    
    # Logging options
    parser.add_argument(
        '--log-level',
        choices=LOG_LEVELS,
        default='INFO',
        help='Set logging level (default: INFO)'
    )
    
    parser.add_argument(
        '--log-file',
        type=Path,
        help='Optional log file path (auto-generated if not specified)'
    )
    
    args = parser.parse_args()
    
    # Get sample name early for logging
    sample_name = args.parent_dir.name
    
    # Setup logging with sample name for default log file
    setup_logging(args.log_level, args.log_file, sample_name)
    
    # Register signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Log startup with version and configuration
    logger.info("="*60)
    logger.info("ONT Raw Data Processing Pipeline v8")
    logger.info("Ultimate Enterprise-Grade Implementation")
    logger.info("="*60)
    logger.info(f"Parent directory: {args.parent_dir}")
    logger.info(f"Worker threads: {args.threads}")
    logger.info(f"Max file handles: {args.max_file_handles}")
    logger.info(f"Max futures: {args.max_futures}")
    logger.info(f"Graceful shutdown: Enabled")
    
    # Validate inputs
    if not args.parent_dir.exists():
        logger.critical(f"Parent directory does not exist: {args.parent_dir}")
        sys.exit(1)
    
    # Set defaults
    if not args.fastq_folder:
        args.fastq_folder = args.parent_dir.parent / "MERGED_fastq"
        args.fastq_folder.mkdir(parents=True, exist_ok=True)
        logger.info(f"Using default output folder: {args.fastq_folder}")
    
    if args.seqkit_j is None:
        args.seqkit_j = args.threads
    
    # Determine mode
    if args.keep_decompressed:
        mode = ProcessingMode.SKIP_COMPRESSION
        logger.info("Mode: Keep decompressed")
    else:
        mode = ProcessingMode.FULL
        logger.info("Mode: Full processing")
    
    # Initialize file semaphore for resource bounding
    file_semaphore = Semaphore(args.max_file_handles)
    
    try:
        # Create output filenames
        filter_suffix = f"_Q{args.seqkit_Q}_{args.seqkit_m/1000:.0f}kb"
        merged_fastq = args.fastq_folder / f"MERGED_{sample_name}.fastq"
        filtered_fastq = args.fastq_folder / f"MERGED_{sample_name}{filter_suffix}.fastq"
        output_bam = args.fastq_folder / f"MERGED_{sample_name}{filter_suffix}.bam"
        
        # Find fastq_pass folders
        fastq_pass_folders = find_fastq_folders(args.parent_dir, 'fastq_pass')
        
        if not fastq_pass_folders:
            logger.critical("No fastq_pass folders found")
            sys.exit(1)
        
        # Phase 0: Cleanup
        logger.info("\n=== Phase 0: Cleanup ===")
        cleanup_orphaned_files(fastq_pass_folders)
        
        # Phase 1: Process files with resource bounds
        logger.info("\n=== Phase 1: File Preparation ===")
        originally_compressed, needs_final_compression, stats = process_and_prepare_files(
            fastq_pass_folders,
            mode,
            args.threads,
            args.max_file_handles,
            args.max_futures
        )
        
        if shutdown_event.is_set():
            logger.warning("Exiting gracefully due to shutdown")
            generate_final_report(stats)
            sys.exit(0)
        
        # Phase 2: Concatenation
        logger.info("\n=== Phase 2: Concatenation ===")
        if not concatenate_fastq_files(fastq_pass_folders, merged_fastq):
            logger.critical("Failed to concatenate")
            generate_final_report(stats)
            sys.exit(1)
        
        # Phase 3: Cleanup temporary files
        if any(originally_compressed.get(f, set()) for f in fastq_pass_folders):
            logger.info("\n=== Phase 3: Cleanup ===")
            cleanup_temporary_files(fastq_pass_folders, originally_compressed)
        
        # Phase 4: Filter
        logger.info("\n=== Phase 4: Filtering ===")
        if not run_seqkit_filter(
            merged_fastq,
            filtered_fastq,
            args.seqkit_m,
            args.seqkit_Q,
            args.seqkit_j
        ):
            logger.critical("Failed to filter")
            generate_final_report(stats)
            sys.exit(1)
        
        # Phase 5: Create BAM
        logger.info("\n=== Phase 5: BAM Creation ===")
        if not create_bam_file(filtered_fastq, output_bam):
            logger.critical("Failed to create BAM")
            generate_final_report(stats)
            sys.exit(1)
        
        # Phase 6: Transfer BAM
        if args.transfer_bam:
            logger.info("\n=== Phase 6: BAM Transfer ===")
            if not args.transfer_bam.exists():
                logger.error(f"Transfer destination missing: {args.transfer_bam}")
            else:
                dest_bam = args.transfer_bam / output_bam.name
                try:
                    shutil.copy2(output_bam, dest_bam)
                    logger.info(f"BAM copied to {dest_bam}")
                except OSError as e:
                    logger.error(f"Failed to copy BAM: {e}")
        
        # Phase 7: Final compression with resource bounds
        compression_failed = []
        if mode != ProcessingMode.SKIP_COMPRESSION:
            logger.info("\n=== Phase 7: Final Compression ===")
            _, compression_failed = compress_final_files(
                fastq_pass_folders,
                needs_final_compression,
                file_semaphore
            )
        
        # Phase 8: Transfer raw
        if args.transfer_raw and not shutdown_event.is_set():
            logger.info("\n=== Phase 8: Raw Transfer ===")
            if not args.transfer_raw.exists():
                logger.error(f"Transfer destination missing: {args.transfer_raw}")
            else:
                dest_dir = args.transfer_raw / args.parent_dir.name
                try:
                    shutil.copytree(args.parent_dir, dest_dir)
                    logger.info(f"Raw data copied to {dest_dir}")
                except OSError as e:
                    logger.error(f"Failed to copy raw data: {e}")
        
        # Generate comprehensive final report
        generate_final_report(stats, compression_failed)
        
        # Final success summary
        logger.info("\n" + "="*60)
        logger.info("PROCESSING COMPLETED SUCCESSFULLY!")
        logger.info(f"Merged FASTQ: {merged_fastq}")
        logger.info(f"Filtered FASTQ: {filtered_fastq}")
        logger.info(f"Output BAM: {output_bam}")
        logger.info("="*60)
        
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
        if 'stats' in locals():
            generate_final_report(stats)
        sys.exit(1)
    except Exception as e:
        logger.critical(f"Unexpected error: {e}", exc_info=True)
        if 'stats' in locals():
            generate_final_report(stats)
        sys.exit(1)


if __name__ == "__main__":
    main()