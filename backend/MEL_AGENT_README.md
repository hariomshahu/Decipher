# MEL Agent - Monitoring, Evaluation & Learning Plan Generator

## 📋 Overview

The MEL Agent is an AI-powered tool that generates comprehensive Monitoring, Evaluation, and Learning (MEL) plans following industry best practices (USAID, UN, World Bank standards). It uses Amazon Nova Pro AI to create detailed, actionable MEL plans based on user-provided program information.

## 🎯 Features

### 1. **Comprehensive MEL Plan Generation**
- Generates complete MEL plans with all standard sections
- Follows industry standards (USAID, UN, World Bank)
- Includes theory of change, logical framework, indicators, and more

### 2. **Key Sections Generated**
- **Executive Summary**: Overview of the MEL plan
- **Program Overview**: Program details, objectives, stakeholders
- **Theory of Change**: Inputs → Activities → Outputs → Outcomes → Impact
- **Logical Framework**: Goal, outcomes, indicators, assumptions
- **Indicators Matrix**: Detailed indicators with baselines, targets, data sources
- **Data Collection Plan**: Methods, tools, timeline, quality assurance
- **Evaluation Plan**: Baseline, midterm, final evaluations, learning studies
- **Data Management**: System, storage, security, access control
- **Analysis and Reporting**: Frequency, schedule, dashboards
- **Learning and Adaptation**: Learning questions, reflection sessions, feedback loops
- **Roles and Responsibilities**: Clear assignment of tasks
- **MEL Budget**: Budget breakdown by activity
- **Risks and Mitigation**: Risk assessment and mitigation strategies

### 3. **User-Friendly Interface**
- Clean, intuitive web interface
- Step-by-step form to input program information
- Real-time plan generation
- View plan in formatted text or JSON
- Download plan as text file

## 🚀 Getting Started

### Access the MEL Agent

1. Start the Flask server:
   ```bash
   python comparison_api.py
   ```

2. Navigate to the MEL Agent:
   ```
   http://localhost:5000/mel
   ```

### Using the MEL Agent

1. **Fill in Program Information**:
   - Program Name (required)
   - Program Description (required)
   - Objectives (optional, can add multiple)
   - Duration, Location, Target Beneficiaries
   - Budget (optional)
   - Sectors (can add multiple)
   - Implementing Organizations (can add multiple)

2. **Generate MEL Plan**:
   - Click "🚀 Generate MEL Plan"
   - Wait 30-60 seconds for AI generation
   - View the generated plan in the right panel

3. **Download or View**:
   - Click "📥 Download as Text" to save the plan as a text file
   - Click "📋 View JSON" to see the structured JSON format

## 🏗️ Architecture

### Backend (`mel_agent_api.py`)

**Key Functions:**
- `generate_mel_plan_template()`: Generates comprehensive MEL plan using AI
- `generate_mel_plan_pdf()`: Formats MEL plan as text for download
- `call_nova_pro()`: Interface to Amazon Nova Pro AI model

**API Endpoints:**
- `POST /api/mel/generate`: Generate a new MEL plan
  - Request: JSON with program information
  - Response: MEL plan (JSON) and formatted text
- `POST /api/mel/format`: Format an existing MEL plan
  - Request: JSON with mel_plan object
  - Response: Formatted text version
- `GET /api/mel/health`: Health check endpoint

### Frontend (`templates/mel_agent.html`)

- Responsive two-column layout
- Left: Input form for program information
- Right: Output display for generated MEL plan
- Features: Dynamic array inputs, loading indicators, download functionality

## 📊 MEL Plan Structure

The generated MEL plan includes:

1. **Executive Summary**: Brief overview (2-3 paragraphs)
2. **Program Overview**: Complete program details
3. **Theory of Change**: Logic model showing causal pathways
4. **Logical Framework**: Goal, outcomes, indicators, assumptions
5. **Indicators**: Comprehensive indicator matrix with:
   - Indicator ID, name, description
   - Type (output/outcome/impact)
   - Baseline and targets
   - Data sources and collection methods
   - Frequency and responsibility
   - Disaggregation requirements

6. **Data Collection Plan**: 
   - Collection methods and tools
   - Timeline and responsibilities
   - Data quality assurance

7. **Evaluation Plan**:
   - Baseline study
   - Midterm evaluation
   - Final evaluation
   - Learning studies

8. **Data Management**: System, storage, security details
9. **Analysis and Reporting**: Schedule and formats
10. **Learning and Adaptation**: Mechanisms for continuous improvement
11. **Roles and Responsibilities**: Clear task assignments
12. **Budget**: MEL budget breakdown
13. **Risks and Mitigation**: Risk assessment

## 🔧 Technical Details

### Dependencies
- Flask: Web framework
- boto3: AWS SDK for Bedrock
- python-dotenv: Environment variable management

### Configuration
- Uses `AWS_REGION` from environment (default: `eu-north-1`)
- Uses Amazon Nova Pro model: `eu.amazon.nova-pro-v1:0`
- Max tokens: 8192 (configurable)

### Integration
- Registered in `comparison_api.py` via `register_mel_agent_routes()`
- Available at `/mel` route for UI
- API endpoints under `/api/mel/*`

## 💡 Best Practices

1. **Provide Detailed Information**:
   - More program details = more comprehensive MEL plan
   - Include all relevant objectives, sectors, and stakeholders

2. **Review Generated Plan**:
   - Always review and customize the generated plan
   - Add specific indicators relevant to your context
   - Adjust timelines and responsibilities as needed

3. **Iterate**:
   - Generate multiple versions with different inputs
   - Compare and combine best elements
   - Refine based on your organization's needs

4. **Validation**:
   - Ensure indicators are SMART (Specific, Measurable, Achievable, Relevant, Time-bound)
   - Verify data collection methods are feasible
   - Check budget allocations are realistic

## 📝 Example Usage

### Example Program Input:
```json
{
  "program_name": "Rural Health Improvement Initiative",
  "description": "A comprehensive program to improve maternal and child health in rural Kenya through capacity building, community engagement, and infrastructure development.",
  "objectives": [
    "Reduce maternal mortality by 30%",
    "Increase skilled birth attendance to 80%",
    "Improve community health worker capacity"
  ],
  "duration": "3 years (2024-2027)",
  "location": "Kenya, Rural Areas",
  "target_beneficiaries": "Pregnant women, mothers, children under 5, community health workers",
  "budget": "$2.5 million USD",
  "sectors": ["Health", "Capacity Building"],
  "organizations": ["Ministry of Health Kenya", "Local NGOs"]
}
```

### Generated Output:
- Comprehensive MEL plan with ~12 sections
- Theory of change specific to rural health
- Indicators aligned with health outcomes
- Data collection methods appropriate for rural context
- Evaluation plan with baseline, midterm, and final evaluations

## 🐛 Troubleshooting

### Common Issues

1. **Generation Fails**:
   - Check AWS credentials and Bedrock access
   - Verify Nova Pro model availability in your region
   - Check network connectivity

2. **Plan Quality**:
   - Provide more detailed program information
   - Be specific about objectives and expected outcomes
   - Include context about implementation environment

3. **JSON Parsing Errors**:
   - Usually auto-handled by the code
   - If persistent, check AI model response format

## 📚 References

The MEL Agent follows standards from:
- USAID Bureau of Resilience and Food Security MEL templates
- UN Development Programme MEL frameworks
- World Bank evaluation guidelines
- Industry best practices for MEL planning

## 🔄 Updates and Improvements

Future enhancements may include:
- Template customization options
- Integration with existing MEL systems
- Indicator library/database
- Automated baseline data suggestions
- Export to PDF/Word formats
- Multi-language support

## 📞 Support

For issues or questions:
- Check server logs for detailed error messages
- Verify all required environment variables are set
- Ensure AWS Bedrock has proper permissions

---

**Version**: 1.0  
**Last Updated**: 2024  
**Status**: Production Ready ✅





