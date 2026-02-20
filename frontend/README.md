# RAG Comparison Frontend

A modern, responsive React frontend for comparing different RAG (Retrieval-Augmented Generation) retrieval methods.

## Features

- **Responsive Design**: Mobile-first design with hamburger menu for mobile devices
- **Interactive Comparison**: Compare multiple retrieval methods side-by-side
- **Real-time Results**: View detailed results with expandable sections
- **Filter Management**: Auto-extract filters or manually specify them
- **Beautiful UI**: Built with Tailwind CSS for a modern look and feel

## Tech Stack

- **React 18**: Modern React with hooks
- **Vite**: Fast build tool and dev server
- **Tailwind CSS**: Utility-first CSS framework
- **API Integration**: Connects to Flask backend (comparison_api.py)

## Project Structure

```
rag-frontend/
├── src/
│   ├── components/
│   │   ├── Navbar.jsx              # Responsive navigation with hamburger menu
│   │   ├── ComparisonForm.jsx      # Form for query input and settings
│   │   └── ResultsDisplay.jsx      # Display comparison results
│   ├── services/
│   │   └── api.js                  # API service layer
│   ├── App.jsx                     # Main application component
│   ├── index.css                   # Tailwind directives
│   └── main.jsx                    # Application entry point
├── .env                            # Environment variables
├── .env.example                    # Environment template
├── tailwind.config.js              # Tailwind configuration
├── postcss.config.js               # PostCSS configuration
└── package.json                    # Dependencies and scripts
```

## Getting Started

### Prerequisites

- Node.js 20+ and npm
- Backend API running on port 5000 (comparison_api.py)

### Installation

1. Install dependencies:
   ```bash
   cd rag-frontend
   npm install
   ```

2. Configure environment variables:
   ```bash
   cp .env.example .env
   ```

   Edit `.env` to set your API URL (default: http://localhost:5000)

3. Start the development server:
   ```bash
   npm run dev
   ```

4. Open your browser to the URL shown (typically http://localhost:5173)

### Building for Production

```bash
npm run build
```

The production-ready files will be in the `dist/` directory.

## API Endpoints Used

The frontend connects to the following backend endpoints:

- `POST /api/compare` - Compare retrieval methods
- `POST /api/extract-filters` - Extract filters from query
- `GET /api/taxonomy` - Get available taxonomy values
- `GET /api/health` - Health check

## Components Overview

### Navbar
- Responsive navigation bar
- Converts to hamburger menu on mobile devices
- Expandable menu with smooth transitions

### ComparisonForm
- Query input with textarea
- Top-K results slider (5-50)
- Auto-extract filters toggle
- Advanced manual filter options
- Form validation and loading states

### ResultsDisplay
- Expandable method sections
- Detailed result cards
- Metadata display
- Document links with S3 presigned URLs
- Performance metrics (time taken, scores)

## Customization

### Changing Colors

Edit `tailwind.config.js` to customize the color scheme:

```javascript
theme: {
  extend: {
    colors: {
      primary: '#your-color',
      // ... more colors
    }
  }
}
```

### API URL

Update the API URL in `.env`:

```
VITE_API_URL=http://your-api-url:port
```

## Development

### Available Scripts

- `npm run dev` - Start development server
- `npm run build` - Build for production
- `npm run preview` - Preview production build
- `npm run lint` - Run ESLint

### Hot Module Replacement

The dev server supports HMR - changes to React components will update instantly without page refresh.

## Browser Support

- Chrome/Edge (latest)
- Firefox (latest)
- Safari (latest)
- Mobile browsers (iOS Safari, Chrome Mobile)

## Contributing

Feel free to submit issues and enhancement requests!
