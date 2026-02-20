# Metadata Statistics Dashboard

## 📊 Overview

This system processes metadata files from S3 and generates beautiful visualizations showing statistics for each metadata field.

## 🚀 Quick Start

### 1. Process Metadata Files

First, run the processing script to generate statistics:

```bash
cd /home/ec2-user/new-rag
python3 process_metadata_stats.py
```

This will:
- Process all metadata files from S3 (`metadata/*.metadata.json`)
- Calculate statistics for all metadata fields
- Upload aggregated stats to S3 (`metadata/stats/aggregated_stats.json`)

### 2. Update Statistics (Future)

To refresh statistics after new documents are added:

```bash
python3 update_metadata_stats.py
```

Or simply run:
```bash
python3 process_metadata_stats.py
```

### 3. View Dashboard

1. Start the backend server:
```bash
python3 comparison_api.py
```

2. Start the frontend:
```bash
cd /home/ec2-user/rag-frontend
npm run dev
```

3. Navigate to: `http://localhost:5173/stats`

## 📈 Statistics Generated

The system generates comprehensive statistics for:

### Geographic Data
- **Top Countries**: Bar chart showing document count per country
- **Top Regions**: Bar chart showing document count per region
- **Unique Countries**: Total count of unique countries

### Sector Data
- **Top Sectors**: Bar chart showing document count per sector
- **Unique Sectors**: Total count of unique sectors

### Beneficiary Data
- **Top Beneficiaries**: Bar chart showing document count per beneficiary group
- **Unique Beneficiaries**: Total count of unique beneficiary types

### Temporal Data
- **Fiscal Years**: Line chart showing document distribution over fiscal years
- **Document Years**: Line chart showing publication year distribution
- **Decade Distribution**: Doughnut chart showing documents by decade

## 📁 Files

- **`process_metadata_stats.py`**: Main script to process metadata and generate stats
- **`update_metadata_stats.py`**: Convenience script to update stats
- **`StatsDashboard.jsx`**: React component displaying beautiful charts
- **`/api/stats`**: Backend endpoint serving statistics from S3

## 🔄 Automated Updates

You can set up a cron job to update statistics periodically:

```bash
# Add to crontab (runs daily at 2 AM)
0 2 * * * cd /home/ec2-user/new-rag && python3 update_metadata_stats.py >> /tmp/stats_update.log 2>&1
```

## 📊 Chart Types

The dashboard uses Chart.js with the following visualizations:

1. **Bar Charts**: Top countries, regions, sectors, beneficiaries
2. **Line Charts**: Temporal trends (fiscal years, document years)
3. **Doughnut Chart**: Decade distribution

All charts are:
- Responsive and interactive
- Beautifully styled with Tailwind CSS
- Mobile-friendly

## 🎨 Features

- **Real-time Data**: Fetches latest stats from S3
- **Beautiful UI**: Modern, gradient-based design
- **Interactive Charts**: Hover for details, zoom, etc.
- **Summary Cards**: Quick overview of key metrics
- **Responsive Design**: Works on all screen sizes

## 📝 Notes

- Statistics are stored in S3 at `metadata/stats/aggregated_stats.json`
- Processing time depends on number of metadata files
- Stats include null counts for data quality insights
- All charts are generated client-side using Chart.js







