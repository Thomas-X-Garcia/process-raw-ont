# Contributing to process-raw-ont

Thank you for your interest in contributing to process-raw-ont! This document provides guidelines and instructions for contributing to this project.

## Author

**Thomas X. Garcia, PhD, HCLD**  
GitHub: [@Thomas-X-Garcia](https://github.com/Thomas-X-Garcia)

## Code of Conduct

This project adheres to high professional and ethical standards befitting software used in clinical and research environments processing sensitive genomic data.

### Our Standards

- **Scientific Rigor**: All contributions must maintain the highest standards of scientific accuracy
- **Data Integrity**: Code must never compromise data integrity or traceability
- **Clinical Safety**: Consider the potential clinical impact of any changes
- **Professional Conduct**: Maintain respectful, professional communication

## How to Contribute

### Reporting Issues

1. **Check existing issues** to avoid duplicates
2. **Use issue templates** when available
3. **Provide detailed information**:
   - Python version and OS
   - Complete error messages
   - Steps to reproduce
   - Sample data characteristics (if relevant)
   - Log files (sanitized of any PHI)

### Suggesting Enhancements

1. **Open a discussion** before implementing major changes
2. **Provide rationale** including:
   - Use case description
   - Expected benefits
   - Potential impact on existing workflows
   - Performance implications

### Pull Requests

#### Before Starting

1. **Fork the repository** and create a feature branch
2. **Discuss major changes** via issue before implementation
3. **Ensure compatibility** with Python 3.8+
4. **Maintain backward compatibility** unless absolutely necessary

#### Development Setup

```bash
# Clone your fork
git clone https://github.com/YOUR_USERNAME/process-raw-ont.git
cd process-raw-ont

# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install development dependencies
pip install -r requirements.txt

# Create feature branch
git checkout -b feature/your-feature-name
```

#### Code Standards

##### Style Guidelines

- Follow PEP 8 with 100-character line limit
- Use type hints for all function signatures
- Format code with Black: `black process-raw-ont.py`
- Lint with pylint: `pylint process-raw-ont.py`
- Type check with mypy: `mypy process-raw-ont.py`

##### Documentation Requirements

- All functions require comprehensive docstrings
- Include parameter types and return values
- Document exceptions that may be raised
- Add inline comments for complex logic
- Update README.md for user-facing changes

##### Testing Requirements

- Write unit tests for new functions
- Ensure existing tests pass
- Add integration tests for new workflows
- Test with both minimum (3.8) and latest Python versions
- Verify no regression in performance

Example test structure:
```python
def test_atomic_decompress_pigz():
    """Test atomic decompression with various file states."""
    # Setup
    test_file = create_test_fastq_gz()
    
    # Execute
    result = atomic_decompress_pigz(test_file, output_path, semaphore)
    
    # Assert
    assert result is True
    assert output_path.exists()
    assert calculate_compression_ratio(output_path, test_file) < 50
```

#### Commit Guidelines

Follow conventional commit format:

```
type(scope): brief description

Longer explanation of the change if necessary. Wrap at 72 characters.

Closes #123
```

Types:
- `feat`: New feature
- `fix`: Bug fix
- `perf`: Performance improvement
- `refactor`: Code restructuring
- `docs`: Documentation changes
- `test`: Test additions/modifications
- `chore`: Maintenance tasks

Examples:
```
feat(compression): add parallel compression for large file batches

fix(atomic): ensure temp files cleaned on keyboard interrupt

perf(concat): optimize batch size for large datasets

docs(readme): add clinical deployment examples
```

#### Submitting Pull Requests

1. **Ensure all tests pass**
   ```bash
   pytest tests/
   ```

2. **Update documentation**
   - README.md for features
   - Docstrings for code
   - CHANGELOG.md for all changes

3. **Create pull request** with:
   - Clear title describing the change
   - Description of what and why
   - Link to related issue(s)
   - Test results/performance metrics
   - Screenshots if UI-related

4. **Address review feedback** promptly

### Performance Considerations

Given the scale of data this tool processes:

- **Memory efficiency**: Use generators over lists where possible
- **Concurrency**: Ensure thread safety for all shared state
- **Resource management**: Test with limited resources
- **Scalability**: Test with datasets of varying sizes (MB to TB)

### Security Considerations

- **Never log PHI/PII**: Sanitize all log messages
- **Validate inputs**: Prevent path traversal attacks
- **Handle sensitive paths**: Ensure proper permission checks
- **Atomic operations**: Prevent data corruption scenarios

## Testing Guidelines

### Test Categories

1. **Unit Tests**: Individual function behavior
2. **Integration Tests**: Multi-component workflows
3. **Performance Tests**: Large dataset handling
4. **Regression Tests**: Backward compatibility
5. **Clinical Validation**: Accuracy and integrity

### Running Tests

```bash
# All tests
pytest

# With coverage
pytest --cov=process_raw_ont --cov-report=html

# Specific test file
pytest tests/test_compression.py

# Performance tests (may take longer)
pytest tests/performance/ -m slow
```

### Test Data

- Use synthetic data for unit tests
- Never commit real genomic data
- Provide data generators for large-scale tests
- Document expected test data format

## Release Process

1. **Version bump** following semantic versioning
2. **Update CHANGELOG.md** with all changes
3. **Run full test suite** including performance tests
4. **Create release notes** highlighting:
   - New features
   - Bug fixes
   - Breaking changes
   - Migration instructions

## Clinical Validation

For changes affecting data processing:

1. **Validate output equivalence** with previous version
2. **Test with diverse ONT datasets**
3. **Verify compression ratios** remain in expected bounds
4. **Confirm idempotency** of operations
5. **Document validation** methodology and results

## Questions?

- Open an [issue](https://github.com/Thomas-X-Garcia/process-raw-ont/issues)
- Review [existing discussions](https://github.com/Thomas-X-Garcia/process-raw-ont/discussions)
- Check the [wiki](https://github.com/Thomas-X-Garcia/process-raw-ont/wiki)

## Acknowledgments

Contributors who help improve this tool are supporting the broader genomics community's efforts to process sequencing data with the highest standards of reliability and integrity. Thank you for your contributions!

## License

By contributing, you agree that your contributions will be licensed under the MIT License.