# Dadlan Climate Monitor - Improvement Plan

## 1. Website Resilience & UX

### 1.1 Settings & Theme
- [ ] Add settings cog menu (⚙) in header with:
  - Light/Dark/Auto theme toggle (respects `prefers-color-scheme`)
  - "Previous version" link to `/classic.html`
  - "Version" info section
- [ ] Implement theme switching via CSS variables and `data-theme` attribute
- [ ] Add system theme detection (`prefers-color-scheme`)

### 1.2 Lab Section
- [ ] Add "#lab" anchor section at bottom of page
- [ ] Add correlation analysis visualizations:
  - Office vs Bedroom temperature scatterplot (correlation coefficient)
  - Office vs Outdoor temperature scatterplot (when weather data available)
  - Time-lag correlation visualization
- [ ] Add simple persistence forecast chart (next-hour temperature estimate)
- [ ] Add statistical analysis text explaining correlation methods

### 1.3 Project Links
- [ ] Add project links at bottom of page:
  - Josh Monitor (https://joshualparris.github.io/josh-monitor/)
  - Dubbo IoT (https://joshhub-gold.vercel.app/monitoring/dubbo-iot)
  - DadLAN (current site)

### 1.4 Data Visualization
- [ ] Add correlation scatterplots using existing `combinedHours()` data
- [ ] Add forecast/persistence chart using existing "warming" trend text logic
- [ ] Add downloadable CSV with correlation fields

### 1.5 Responsive Design
- [ ] Ensure all new elements are mobile-responsive
- [ ] Test on all screen sizes (desktop, tablet, mobile)

### 1.6 Performance
- [ ] Ensure all new elements load efficiently
- [ ] Verify no performance degradation on mobile networks

### 1.7 Accessibility
- [ ] Add ARIA labels to all new interactive elements
- [ ] Ensure color contrast meets WCAG 2.1 AA standards
- [ ] Add keyboard navigation support

### 1.8 Accessibility Testing
- [ ] Test all new functionality with keyboard navigation
- [ ] Verify screen reader compatibility
- [ ] Test with high contrast mode

## 2. Data Collection & Resilience

### 2.1 Backup System
- [ ] Implement daily backup retention for 35 days
- [ ] Add daily integrity checks for backup files
- [ ] Verify backup restoration process works after outages

### 2.2 Offline Capability
- [ ] Implement offline dashboard view with cached data
- [ ] Add clear offline status indicator
- [ ] Enable automatic reconnection when connection restored

### 2.3 Data Integrity
- [ ] Add timestamp validation for all incoming data
- [ ] Add age verification for incoming data (reject stale data)
- [ ] Add data source attribution in all visualizations

### 2.4 Offline Storage
- [ ] Add localStorage persistence for offline mode
- [ ] Add graceful degradation when offline

### 2.5 Error Handling
- [ ] Add clear error messages for all feed failures
- [ ] Add retry logic with exponential backoff
- [ ] Add offline mode indicator with reconnect button

### 2.6 Security
- [ ] Ensure all external API calls use HTTPS
- [ ] Add CSP headers to prevent XSS
- [ ] Add rate limiting for API calls

### 2.7 Monitoring
- [ ] Add health check endpoint for status monitoring
- [ ] Add metrics collection for feed latency and error rates
- [ ] Add alerting for sustained feed failures

## 3. Data Analysis & Correlation

### 3.1 Correlation Analysis
- [ ] Add scatterplot showing office vs bedroom temperature correlation
- [ ] Add correlation coefficient display (r-value) in stats section
- [ ] Add office vs outdoor temperature correlation (using Open-Meteo data)
- [ ] Add time-lag analysis between different locations

### 3.2 Forecasting
- [ ] Implement persistence model (current hour → next hour)
- [ ] Add forecast error visualization (MAE, RMSE)
- [ ] Add confidence intervals for predictions

### 3.3 Time Series Analysis
- [ ] Add seasonal decomposition plots
- [ ] Add trend detection visualization
- [ ] Add anomaly detection visualization

### 3.4 Data Export
- [ ] Add CSV export with correlation-ready fields
- [ ] Add JSON export for programmatic access
- [ ] Add CSV template for external analysis

### 3.5 Scientific Rigor
- [ ] Add methodology notes for all analyses
- [ ] Include confidence intervals on all statistical visualizations
- [ ] Document data collection methodology

### 3.6 Data Sources
- [ ] Document all data source URLs and access methods
- [ ] Add versioning for historical data comparisons

## 4. Testing & Validation

### 4.1 Functional Testing
- [ ] Test all new interactive elements
- [ ] Verify theme switching works on all devices
- [ ] Test offline mode functionality
- [ ] Verify CSV/JSON export formats

### 4.2 Regression Testing
- [ ] Ensure existing charts and features still work
- [ ] Verify no regression in data loading
- [ ] Test theme switching doesn't break existing functionality

### 4.3 Performance Testing
- [ ] Test page load times on 3G/4G connections
- [ ] Verify mobile responsiveness
- [ ] Test on different browsers (Chrome, Firefox, Safari)

### 4.4 Accessibility Testing
- [ ] Verify WCAG 2.1 AA compliance
- [ ] Test with screen readers
- [ ] Verify keyboard navigation works for all new elements

### 4.5 Security Testing
- [ ] Verify no XSS vulnerabilities
- [ ] Verify CSP headers are correctly set
- [ ] Verify all external URLs use HTTPS

## 5. Deployment & Maintenance

### 5.1 Deployment
- [ ] Ensure all new assets load correctly on Vercel
- [ ] Verify theme toggle works on all pages
- [ ] Verify `#lab` section loads properly

### 5.2 Version Control
- [ ] Commit changes with clear messages
- [ ] Maintain semantic versioning for releases
- [ ] Document major changes in CHANGELOG.md

### 5.3 Documentation
- [ ] Update README with new features
- [ ] Document usage of settings menu
- [ ] Document correlation analysis methodology

### 5.4 Monitoring
- [ ] Add basic analytics for usage patterns
- [ ] Set up alerts for feed failures
- [ ] Implement usage metrics for correlation analysis

## 6. Known Limitations

- [ ] Correlation analysis requires live data (currently using placeholder values)
- [ ] Forecasting model is simple persistence; needs more sophisticated models
- [ ] Some correlation visualizations require more data for meaningful results
- [ ] Accessibility improvements needed for all new interactive elements

## 6. Next Steps

1. Implement settings cog menu and theme toggle
2. Add `#lab` section with correlation visualizations
3. Add project links at bottom of page
4. Create and publish numbered improvement plan document
5. Test all changes thoroughly
6. Deploy to live site and verify functionality

*Last updated: 2026-12-19*