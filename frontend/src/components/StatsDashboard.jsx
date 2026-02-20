import { useState, useEffect } from 'react';
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  LineElement,
  PointElement,
  ArcElement,
  Title,
  Tooltip,
  Legend,
  Filler
} from 'chart.js';
import { Bar, Line, Doughnut } from 'react-chartjs-2';

// Register Chart.js components
ChartJS.register(
  CategoryScale,
  LinearScale,
  BarElement,
  LineElement,
  PointElement,
  ArcElement,
  Title,
  Tooltip,
  Legend,
  Filler
);

function StatsDashboard() {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    fetchStats();
  }, []);

  const fetchStats = async () => {
    try {
      const API_BASE_URL = import.meta.env.VITE_API_URL || '';
      const response = await fetch(`${API_BASE_URL}/api/stats`);
      const data = await response.json();
      if (data.success) {
        setStats(data.stats);
      } else {
        setError(data.error || 'Failed to load statistics');
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const colorPalette = [
    'rgba(99, 102, 241, 0.8)',
    'rgba(16, 185, 129, 0.8)',
    'rgba(245, 158, 11, 0.8)',
    'rgba(236, 72, 153, 0.8)',
    'rgba(59, 130, 246, 0.8)',
    'rgba(139, 92, 246, 0.8)',
    'rgba(245, 101, 101, 0.8)',
    'rgba(72, 187, 120, 0.8)',
    'rgba(79, 209, 197, 0.8)',
    'rgba(251, 191, 36, 0.8)'
  ];

  const getColorArray = (count) =>
    Array.from({ length: count }, (_, idx) => colorPalette[idx % colorPalette.length]);

  const filterUnknownEntries = (items = []) =>
    items.filter(item => item?.name && item.name.toLowerCase() !== 'unknown');

  const filterUnknownObject = (obj = {}) => {
    const result = {};
    Object.entries(obj).forEach(([key, value]) => {
      if (key && key.toLowerCase() !== 'unknown') {
        result[key] = value;
      }
    });
    return result;
  };

  const extractYearFromLabel = (label = '') => {
    const match = label.match(/(19|20)\d{2}/);
    return match ? parseInt(match[0], 10) : null;
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-[#00A17D] mx-auto"></div>
          <p className="mt-4 text-[#3B3838] font-secondary">Loading statistics...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex items-center justify-center h-screen">
        <div className="text-center bg-red-50 border border-red-200 rounded-lg p-6 max-w-md">
          <p className="text-[#da0101] font-semibold font-primary">Error</p>
          <p className="text-[#da0101] mt-2 font-secondary">{error}</p>
        </div>
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="flex items-center justify-center h-screen">
        <div className="text-center">
          <p className="text-[#3B3838] font-secondary">No statistics available</p>
        </div>
      </div>
    );
  }

  // Chart configurations
  const chartOptions = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        position: 'top',
      },
      tooltip: {
        mode: 'index',
        intersect: false,
      },
    },
    scales: {
      y: {
        beginAtZero: true,
      },
    },
  };

  const lineChartOptions = {
    ...chartOptions,
    elements: {
      line: {
        tension: 0.4,
        fill: true,
      },
    },
  };

  const doughnutOptions = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        position: 'top',
      },
      tooltip: {
        callbacks: {
          label: (context) => {
            const label = context.label || '';
            const value = context.raw || 0;
            return `${label}: ${Number(value).toLocaleString()} documents`;
          },
        },
      },
    },
  };

  // Prepare data for charts
  const topSectors = filterUnknownEntries(stats.sectors?.top_sectors || []);
  const topCountriesData = {
    labels: stats.geographic?.top_countries?.slice(0, 10).map(c => c.name) || [],
    datasets: [{
      label: 'Documents',
      data: stats.geographic?.top_countries?.slice(0, 10).map(c => c.count) || [],
      backgroundColor: 'rgba(99, 102, 241, 0.8)',
      borderColor: 'rgba(99, 102, 241, 1)',
      borderWidth: 1,
    }],
  };

  const topRegionsData = {
    labels: stats.geographic?.top_regions?.slice(0, 10).map(r => r.name) || [],
    datasets: [{
      label: 'Documents',
      data: stats.geographic?.top_regions?.slice(0, 10).map(r => r.count) || [],
      backgroundColor: 'rgba(16, 185, 129, 0.8)',
      borderColor: 'rgba(16, 185, 129, 1)',
      borderWidth: 1,
    }],
  };

  const topSectorsData = {
    labels: topSectors.slice(0, 10).map(s => s.name) || [],
    datasets: [{
      label: 'Documents',
      data: topSectors.slice(0, 10).map(s => s.count) || [],
      backgroundColor: 'rgba(245, 158, 11, 0.8)',
      borderColor: 'rgba(245, 158, 11, 1)',
      borderWidth: 1,
    }],
  };

  const topBeneficiariesData = {
    labels: stats.beneficiaries?.top_beneficiaries?.slice(0, 10).map(b => b.name) || [],
    datasets: [{
      label: 'Documents',
      data: stats.beneficiaries?.top_beneficiaries?.slice(0, 10).map(b => b.count) || [],
      backgroundColor: 'rgba(236, 72, 153, 0.8)',
      borderColor: 'rgba(236, 72, 153, 1)',
      borderWidth: 1,
    }],
  };

  // Temporal data - Fiscal Years
  let fiscalYears = stats.temporal?.fiscal_years;
  if (!fiscalYears || Object.keys(fiscalYears).length === 0) {
    fiscalYears = stats.fields?.fiscal_year?.counts || {};
  }
  fiscalYears = filterUnknownObject(fiscalYears);
  const fiscalYearEntries = Object.entries(fiscalYears).sort((a, b) => {
    const yearA = extractYearFromLabel(a[0]) || 0;
    const yearB = extractYearFromLabel(b[0]) || 0;
    return yearA - yearB;
  });
  const fiscalYearLabels = fiscalYearEntries.map(([label]) => label);
  const fiscalYearData = {
    labels: fiscalYearLabels,
    datasets: [{
      label: 'Documents by Fiscal Year',
      data: fiscalYearEntries.map(([, value]) => value),
      borderColor: 'rgba(99, 102, 241, 1)',
      backgroundColor: 'rgba(99, 102, 241, 0.1)',
      borderWidth: 2,
      fill: true,
      tension: 0.4,
    }],
  };

  // Temporal data - Document Years
  const documentYears = stats.temporal?.document_years || {};
  const documentYearLabels = Object.keys(documentYears).sort();
  const documentYearData = {
    labels: documentYearLabels,
    datasets: [{
      label: 'Documents by Publication Year',
      data: documentYearLabels.map(year => documentYears[year]),
      borderColor: 'rgba(16, 185, 129, 1)',
      backgroundColor: 'rgba(16, 185, 129, 0.1)',
      borderWidth: 2,
      fill: true,
      tension: 0.4,
    }],
  };

  // Decade distribution
  const decades = stats.temporal?.decade_distribution || {};
  const sortedDecades = Object.keys(decades).sort();
  const decadeData = {
    labels: sortedDecades,
    datasets: [{
      label: 'Documents',
      data: sortedDecades.map(decade => decades[decade]),
      backgroundColor: getColorArray(sortedDecades.length),
      borderWidth: 1,
    }],
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-white to-[#00A17D]/20 p-6">
      <div className="max-w-7xl mx-auto">
        {/* Header */}
        <div className="bg-gradient-to-r from-white to-[#00A17D]/10 rounded-lg shadow-md p-6 mb-6">
          <h1 className="text-3xl font-bold text-[#00A17D] mb-2 font-primary">Metadata Statistics Dashboard</h1>
          <p className="text-[#3B3838] font-secondary">
            Generated: {new Date(stats.generated_at).toLocaleString()}
          </p>
          <div className="mt-4 grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="bg-gradient-to-r from-[#00A17D]/10 to-[#00A17D]/5 rounded-lg p-4">
              <p className="text-sm text-[#00A17D] font-medium font-primary">Total Documents</p>
              <p className="text-2xl font-bold text-[#00A17D] font-primary">{stats.total_documents?.toLocaleString() || 0}</p>
            </div>
            <div className="bg-gradient-to-r from-[#575A88]/10 to-[#575A88]/5 rounded-lg p-4">
              <p className="text-sm text-[#575A88] font-medium font-primary">Unique Countries</p>
              <p className="text-2xl font-bold text-[#575A88] font-primary">{stats.fields?.country?.unique_countries || 0}</p>
            </div>
            <div className="bg-gradient-to-r from-[#2A1055]/10 to-[#2A1055]/5 rounded-lg p-4">
              <p className="text-sm text-[#2A1055] font-medium font-primary">Unique Sectors</p>
              <p className="text-2xl font-bold text-[#2A1055] font-primary">{stats.fields?.sectors?.unique_sectors || 0}</p>
            </div>
            <div className="bg-gradient-to-r from-[#00A17D]/20 to-[#00A17D]/10 rounded-lg p-4">
              <p className="text-sm text-[#00A17D] font-medium font-primary">Unique Beneficiaries</p>
              <p className="text-2xl font-bold text-[#00A17D] font-primary">{stats.fields?.target_beneficiaries?.unique_beneficiaries || 0}</p>
            </div>
          </div>
        </div>

        {/* Charts Grid */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* Top Countries */}
          <div className="bg-white rounded-lg shadow-md p-6">
            <h2 className="text-xl font-semibold text-[#00A17D] mb-4 font-primary">Top 10 Countries</h2>
            <div className="h-80">
              <Bar data={topCountriesData} options={chartOptions} />
            </div>
          </div>

          {/* Top Regions */}
          <div className="bg-white rounded-lg shadow-md p-6">
            <h2 className="text-xl font-semibold text-[#00A17D] mb-4 font-primary">Top 10 Regions</h2>
            <div className="h-80">
              <Bar data={topRegionsData} options={chartOptions} />
            </div>
          </div>

          {/* Top Sectors */}
          <div className="bg-white rounded-lg shadow-md p-6">
            <h2 className="text-xl font-semibold text-gray-800 mb-4">Top 10 Sectors</h2>
            <div className="h-80">
              <Bar data={topSectorsData} options={chartOptions} />
            </div>
          </div>

          {/* Top Beneficiaries */}
          <div className="bg-white rounded-lg shadow-md p-6">
            <h2 className="text-xl font-semibold text-gray-800 mb-4">Top 10 Target Beneficiaries</h2>
            <div className="h-80">
              <Bar data={topBeneficiariesData} options={chartOptions} />
            </div>
          </div>

          {/* Fiscal Years Timeline */}
          <div className="bg-white rounded-lg shadow-md p-6">
            <h2 className="text-xl font-semibold text-gray-800 mb-4">Documents by Fiscal Year</h2>
            <div className="h-80">
              <Line data={fiscalYearData} options={lineChartOptions} />
            </div>
          </div>

          {/* Document Years Timeline */}
          <div className="bg-white rounded-lg shadow-md p-6">
            <h2 className="text-xl font-semibold text-gray-800 mb-4">Documents by Publication Year</h2>
            <div className="h-80">
              <Line data={documentYearData} options={lineChartOptions} />
            </div>
          </div>

          {/* Decade Distribution */}
          <div className="bg-white rounded-lg shadow-md p-6 lg:col-span-2">
            <h2 className="text-xl font-semibold text-gray-800 mb-4">Document Distribution by Decade</h2>
            <div className="h-80">
              <Doughnut data={decadeData} options={doughnutOptions} />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default StatsDashboard;

