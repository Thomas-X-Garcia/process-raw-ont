# process-raw-ont

**Enterprise-grade Oxford Nanopore raw data processing pipeline with clinical data integrity standards**

Author: Thomas X. Garcia, PhD, HCLD  
GitHub: [https://github.com/Thomas-X-Garcia](https://github.com/Thomas-X-Garcia)

## Overview

`process-raw-ont` is a production-grade Python pipeline designed for automated processing and transfer of Oxford Nanopore Technologies (ONT) sequencing data. Developed with clinical laboratory standards in mind, this tool addresses critical challenges in managing high-throughput sequencing data where data integrity, traceability, and reliability are paramount.

## Scientific Rationale

### The Data Integrity Challenge

Modern nanopore sequencing generates massive datasets (often >100GB per run) consisting of thousands of FASTQ files that must be:
- **Preserved** in their original form for regulatory compliance
- **Processed** through quality control pipelines
- **Transferred** to multiple locations for backup and analysis
- **Verified** for integrity at each step

In clinical and research settings processing sensitive human genomic data, even minor data corruption or loss can have significant consequences:
- **Clinical Impact**: Corrupted reads could lead to missed variant calls affecting patient diagnosis
- **Research Impact**: Data loss compromises reproducibility and statistical power
- **Regulatory Impact**: Inability to demonstrate data integrity violates CLIA/CAP requirements

### Our Solution

This pipeline implements multiple layers of protection inspired by database ACID principles:

1. **Atomicity**: File operations use temporary files with atomic rename operations, ensuring files are either completely processed or left unchanged
2. **Consistency**: Compression ratios are validated against empirically-derived bounds (42-48% for ONT data) to detect corruption
3. **Isolation**: Concurrent operations are bounded by semaphores to prevent resource exhaustion
4. **Durability**: Comprehensive logging provides complete audit trails for regulatory compliance

## Key Features

### Data Integrity & Safety
- **Atomic file operations** using temp-file + rename pattern eliminates partial write corruption
- **Compression validation** with empirically-derived ratio bounds (42-48% for ONT FASTQ)
- **Idempotent processing** via timestamp-based state management
- **Automatic corruption detection** through gzip integrity verification

### Performance & Scalability
- **Concurrent processing** with configurable thread pools
- **Resource bounding** via semaphores prevents file descriptor exhaustion
- **Lazy evaluation** with generators for constant memory footprint
- **Batch concatenation** avoids command-line length limits

### Operational Excellence
- **Graceful shutdown** handling (SIGINT/SIGTERM) for containerized environments
- **Comprehensive audit logging** with automatic log file generation
- **Detailed failure reporting** with actionable file lists
- **Multi-destination transfer** support for backup and processing paths

## Installation

### Prerequisites

- Python 3.8+ (3.9+ recommended for enhanced shutdown features)
- pigz (parallel gzip)
- seqkit (sequence toolkit)
- samtools

### Install Dependencies

```bash
# System dependencies (Ubuntu/Debian)
sudo apt-get update
sudo apt-get install -y pigz samtools

# Install seqkit
wget https://github.com/shenwei356/seqkit/releases/download/v2.5.1/seqkit_linux_amd64.tar.gz
tar -xvf seqkit_linux_amd64.tar.gz
sudo mv seqkit /usr/local/bin/

# Python dependencies
pip install -r requirements.txt
```

### Quick Start

```bash
# Clone the repository
git clone https://github.com/Thomas-X-Garcia/process-raw-ont.git
cd process-raw-ont

# Basic usage
python3 process-raw-ont.py /path/to/ont/run/directory

# Production usage with transfers
python3 process-raw-ont.py /data/ont_run \
    --transfer-bam /mnt/analysis/bam_files \
    --transfer-raw /mnt/backup/raw_data \
    --threads 24 \
    --log-level INFO
```

## Usage

### Basic Command Structure

```bash
python3 process-raw-ont.py [OPTIONS] PARENT_DIR
```

### Required Arguments

- `PARENT_DIR`: Parent directory containing ONT run with fastq_pass subfolders

### Optional Arguments

#### Output Options
- `--fastq-folder PATH`: Output directory for merged FASTQ/BAM (default: PARENT_DIR/../MERGED_fastq)
- `--transfer-bam PATH`: Directory to copy final BAM file
- `--transfer-raw PATH`: Directory to copy entire run directory after processing

#### Processing Options
- `-t, --threads N`: Number of worker threads (default: 12)
- `--max-file-handles N`: Max simultaneous file operations (default: 100)
- `--max-futures N`: Max concurrent futures (default: 1000)
- `--keep-decompressed`: Skip final compression (for active sequencing)

#### Filtering Options
- `--seqkit-m N`: Minimum read length in bases (default: 1000)
- `--seqkit-Q N`: Minimum quality score (default: 20)
- `--seqkit-j N`: Threads for seqkit (defaults to --threads value)

#### Logging Options
- `--log-level LEVEL`: Set logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)
- `--log-file PATH`: Log file path (auto-generated if not specified)

### Usage Examples

#### Standard Processing
```bash
python3 process-raw-ont.py /data/MinION_run_001
```

#### Clinical Production Pipeline
```bash
python3 process-raw-ont.py /data/patient_sample_WGS \
    --transfer-bam /mnt/clinical/bam_archive \
    --transfer-raw /mnt/backup/raw_sequencing \
    --threads 24 \
    --seqkit-m 1500 \
    --seqkit-Q 15 \
    --log-level INFO
```

#### Active Sequencing (No Compression)
```bash
python3 process-raw-ont.py /data/active_run \
    --keep-decompressed \
    --transfer-bam /mnt/analysis/live \
    --threads 8
```

#### High-Performance Processing
```bash
python3 process-raw-ont.py /data/promethion_run \
    --threads 48 \
    --max-file-handles 200 \
    --max-futures 2000 \
    --log-level DEBUG
```

## Pipeline Workflow

1. **Discovery Phase**: Recursively finds all `fastq_pass` directories
2. **Cleanup Phase**: Removes orphaned temporary files from previous runs
3. **Preparation Phase**: 
   - Analyzes compression state of all files
   - Decompresses files as needed (parallel)
   - Tracks originally compressed files
4. **Concatenation Phase**: Merges all FASTQ files (batched)
5. **Cleanup Phase**: Removes temporary decompressed files
6. **Filtering Phase**: Applies quality/length filters via seqkit
7. **BAM Creation Phase**: Converts to unaligned BAM format
8. **Transfer Phase**: Copies BAM/raw data to specified locations
9. **Compression Phase**: Compresses uncompressed files (unless --keep-decompressed)
10. **Reporting Phase**: Generates comprehensive summary with failure details

## Data Integrity Features

### Atomic Operations
All file operations use a temporary file + atomic rename pattern:
```python
# Never leaves partial files on failure
temp_file = create_temp()
process_to_temp(temp_file)
atomic_rename(temp_file, final_file)
```

### Compression Validation
Empirically-derived compression ratios for ONT FASTQ (based on 771 file pairs):
- Mean: 45.38%
- StdDev: 0.43%
- Bounds: 42-48%

Files outside these bounds trigger warnings and manual review.

### Idempotent Processing
Timestamp-based decision making ensures operations are safely repeatable:
- Detects pigz -dk file pairs (identical timestamps)
- Determines original vs derived files
- Skips unnecessary reprocessing

## Performance Optimization

### Concurrency Model
- **Decompression**: Parallel (pigz -d uses single thread per file)
- **Compression**: Serial (pigz uses all cores internally)
- **File Analysis**: Parallel with lazy evaluation
- **Concatenation**: Batched to avoid argument limits

### Resource Management
- Semaphore-bounded file operations prevent descriptor exhaustion
- Limited futures in flight prevent memory overflow
- Generator-based file discovery for constant memory usage

## Monitoring & Debugging

### Automatic Logging
Every run generates a timestamped log file:
```
process_raw_SAMPLE_NAME_YYYYMMDD_HHMMSS.log
```

### Log Levels
- **DEBUG**: Detailed operation traces
- **INFO**: Normal operational messages
- **WARNING**: Unusual conditions (e.g., compression ratios)
- **ERROR**: Recoverable failures
- **CRITICAL**: Fatal errors requiring intervention

### Final Report
Comprehensive summary includes:
- Processing statistics
- List of failed files requiring attention
- Compression failures
- Sample of skipped files

## Clinical & Regulatory Compliance

This pipeline addresses key regulatory requirements:

### CLIA/CAP Compliance
- Complete audit trails via comprehensive logging
- Data integrity verification at each step
- Original data preservation
- Chain of custody through transfer logging

### HIPAA Considerations
- No PHI in log files (only technical metadata)
- Secure transfer to designated paths only
- Atomic operations prevent data exposure

### GxP Principles
- Validated compression ratios
- Idempotent operations
- Comprehensive error handling
- Graceful failure modes

## Architecture & Design

### Design Principles
1. **Fail-Safe**: Errors leave data in original state
2. **Observable**: Comprehensive logging and reporting
3. **Scalable**: Handles millions of files efficiently
4. **Resilient**: Graceful degradation under load
5. **Maintainable**: Clear separation of concerns

### Key Components
- `FileProcessor`: Encapsulates processing logic
- `ProcessingStats`: Thread-safe statistics tracking
- `Semaphore`: Bounds resource usage
- `ThreadPoolExecutor`: Manages concurrent operations

## Contributing

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

MIT License - see [LICENSE](LICENSE) for details

## Author

**Thomas X. Garcia, PhD, HCLD**  
High Complexity Laboratory Director  
GitHub: [@Thomas-X-Garcia](https://github.com/Thomas-X-Garcia)

## Related Projects

- [TRACE](https://github.com/Thomas-X-Garcia/TRACE) - Genomic analysis pipeline
- [classify-Y-del](https://github.com/Thomas-X-Garcia/classify-Y-del) - Y chromosome deletion classifier
- [CNVgenie](https://github.com/Thomas-X-Garcia/CNVgenie) - Copy number variation analysis

## Citation

If you use this software in your research, please cite:

```
Garcia, T.X. (2024). process-raw-ont: Enterprise-grade Oxford Nanopore 
raw data processing pipeline. GitHub. 
https://github.com/Thomas-X-Garcia/process-raw-ont
```

## Support

For issues, questions, or suggestions, please:
1. Check the [documentation](https://github.com/Thomas-X-Garcia/process-raw-ont/wiki)
2. Search [existing issues](https://github.com/Thomas-X-Garcia/process-raw-ont/issues)
3. Open a [new issue](https://github.com/Thomas-X-Garcia/process-raw-ont/issues/new) if needed

---

*Developed for clinical and research laboratories processing sensitive genomic data with uncompromising standards for data integrity and reliability.*