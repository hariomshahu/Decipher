# MEL Plan Generation Test Scripts

This directory contains test scripts to compare the old (single-step) vs new (multi-step) MEL plan generation methods.

## Files

1. **`test_mel_generation_comparison.py`** - Full comparison test suite
   - Tests multiple program cases
   - Comprehensive metrics and reporting
   - Generates detailed comparison reports

2. **`test_mel_quick.py`** - Quick test script
   - Tests single program case
   - Faster execution for rapid iteration
   - Good for initial testing

3. **`mel_agent_improvements.py`** - Improved generation functions
   - Multi-step generation
   - Source data extraction
   - Improved query generation
   - JSON repair utilities

## Prerequisites

1. **Environment Setup**:
   ```bash
   cd /home/ec2-user/new-rag
   # Make sure .env file has AWS credentials
   ```

2. **Dependencies**:
   - Python 3.8+
   - Required packages (should already be installed):
     - boto3
     - flask
     - python-dotenv
   - Access to:
     - AWS Bedrock (Nova Pro model)
     - Retrieval system (RetrievalComparison)
     - Filter extractor (FilterExtractor)

## Running the Tests

### Quick Test (Recommended for First Run)

```bash
cd /home/ec2-user/new-rag
python test_mel_quick.py
```

This will:
- Test one program case
- Compare old vs new methods
- Show basic metrics
- Save results to `quick_test_results_YYYYMMDD_HHMMSS.json`

**Expected time**: 5-10 minutes (depends on LLM response time)

### Full Comparison Test

```bash
cd /home/ec2-user/new-rag
python test_mel_generation_comparison.py
```

This will:
- Test 3 different program cases
- Generate comprehensive comparison report
- Save detailed results and report files

**Expected time**: 15-30 minutes

## Output Files

### Quick Test Outputs:
- `quick_test_results_YYYYMMDD_HHMMSS.json` - JSON results

### Full Test Outputs:
- `mel_comparison_report_YYYYMMDD_HHMMSS.txt` - Human-readable report
- `mel_comparison_results_YYYYMMDD_HHMMSS.json` - Detailed JSON results (without full plans)

## What Gets Tested

### Metrics Compared:

1. **Success Rate**: Did generation complete without errors?
2. **Generation Time**: How long did each method take?
3. **Plan Completeness**: Are all required sections present?
4. **Indicator Count**: How many indicators were generated?
5. **Citation Quality**: How many source citations are included?
6. **Section Coverage**: Which sections have citations?

### Test Cases:

1. **Health Program - Basic**: Standard health program with good detail
2. **Education Program - Detailed**: Education program with comprehensive info
3. **Agriculture Program - Minimal**: Program with minimal information

## Understanding the Results

### Success Indicators:
- ✓ Both methods succeed → Compare quality metrics
- ✗ One method fails → Check error messages
- ✗ Both fail → Check environment/credentials

### Quality Metrics:

**Completeness Score** (0-100%):
- 90-100%: Excellent - All sections present
- 70-89%: Good - Most sections present
- <70%: Needs improvement - Missing key sections

**Citation Count**:
- Higher is generally better (shows source utilization)
- Look for citations in: indicators, baselines, targets, methods

**Time Comparison**:
- New method may be slower (multi-step)
- But should produce better quality
- Trade-off: Time vs Quality

## Troubleshooting

### Import Errors:
```
Error: Could not import from mel_agent_api
```
**Solution**: Make sure you're in the `/home/ec2-user/new-rag` directory

### AWS/Bedrock Errors:
```
Error calling Nova Pro: ...
```
**Solution**: 
- Check AWS credentials in `.env`
- Verify Bedrock access in AWS region
- Check model ID: `eu.amazon.nova-pro-v1:0`

### Retrieval Errors:
```
Error in retrieval: ...
```
**Solution**:
- Check retrieval system initialization
- Verify S3 bucket access
- Check filter extractor is working

### JSON Parsing Errors:
```
Error parsing JSON: ...
```
**Solution**:
- This is what we're testing - new method should handle this better
- Check if repair_json function is being used

## Expected Improvements

When the new method works correctly, you should see:

1. **Better Citations**: More source citations in the plan
2. **More Complete Plans**: Higher completeness scores
3. **Better Error Handling**: Fewer JSON parsing failures
4. **More Indicators**: Better extraction from sources
5. **Structured Progress**: Clear step-by-step generation

## Next Steps

After running tests:

1. **Review the reports** to see which method performs better
2. **Check error logs** if any tests fail
3. **Compare output quality** by examining generated plans
4. **Integrate improvements** if new method shows better results

## Integration

To integrate the new method into production:

1. Review test results
2. Update `mel_agent_api.py` to use new functions
3. Add feature flag to toggle between methods
4. Monitor production metrics
5. Gradually roll out to all users

See `MEL_AGENT_IMPROVEMENTS.md` for integration details.



