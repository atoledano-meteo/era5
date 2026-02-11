#!/usr/bin/env python3
"""
ERA5 Data Downloader with Parallel Processing
==============================================

Professional tool for downloading ERA5 reanalysis data optimized for WRF/WPS preprocessing.
Supports parallel downloads, flexible configuration, and robust error handling.

Author: Enhanced for HPC environments
Date: 2026-02-11
"""

import os
import sys
import yaml
import logging
import cdsapi
from datetime import datetime, timedelta
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Dict, List, Tuple, Optional
import argparse


# ============================================================================
# CONFIGURATION AND SETUP
# ============================================================================

class ERA5Config:
    """Configuration manager for ERA5 downloads"""
    
    def __init__(self, config_file: str):
        """
        Initialize configuration from YAML file
        
        Args:
            config_file: Path to YAML configuration file
        """
        with open(config_file, 'r') as f:
            self.config = yaml.safe_load(f)
        
        self._validate_config()
        self._setup_directories()
    
    def _validate_config(self):
        """Validate required configuration parameters"""
        required_keys = ['temporal', 'spatial', 'output', 'download']
        for key in required_keys:
            if key not in self.config:
                raise ValueError(f"Missing required configuration section: {key}")
    
    def _setup_directories(self):
        """Create output directories if they don't exist"""
        output_dir = Path(self.config['output']['base_dir'])
        
        # Create subdirectories
        for subdir in ['pressure_levels', 'single_levels', 'logs', 'temp']:
            (output_dir / subdir).mkdir(parents=True, exist_ok=True)
    
    def get(self, *keys):
        """Safely get nested configuration values"""
        value = self.config
        for key in keys:
            value = value.get(key, {})
        return value


# ============================================================================
# LOGGING SETUP
# ============================================================================

def setup_logging(log_dir: str, log_level: str = 'INFO') -> logging.Logger:
    """
    Configure logging for the downloader
    
    Args:
        log_dir: Directory for log files
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
    
    Returns:
        Configured logger instance
    """
    log_file = Path(log_dir) / f"era5_download_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
    
    # Create logger
    logger = logging.getLogger('ERA5Downloader')
    logger.setLevel(getattr(logging, log_level.upper()))
    
    # File handler
    file_handler = logging.FileHandler(log_file)
    file_handler.setLevel(logging.DEBUG)
    file_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_formatter)
    
    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(getattr(logging, log_level.upper()))
    console_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_formatter)
    
    # Add handlers
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    logger.info(f"Logging initialized. Log file: {log_file}")
    return logger


# ============================================================================
# DATE GENERATION UTILITIES
# ============================================================================

def generate_date_chunks(start_date: str, end_date: str, chunk_size: str = 'month') -> List[Tuple[str, str]]:
    """
    Generate date chunks for parallel processing
    
    Args:
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
        chunk_size: Size of chunks ('day', 'week', 'month')
    
    Returns:
        List of (start, end) date tuples
    """
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    
    chunks = []
    current = start
    
    if chunk_size == 'month':
        while current <= end:
            # Get last day of current month
            if current.month == 12:
                chunk_end = datetime(current.year + 1, 1, 1) - timedelta(days=1)
            else:
                chunk_end = datetime(current.year, current.month + 1, 1) - timedelta(days=1)
            
            chunk_end = min(chunk_end, end)
            chunks.append((current.strftime("%Y-%m-%d"), chunk_end.strftime("%Y-%m-%d")))
            
            # Move to next month
            if current.month == 12:
                current = datetime(current.year + 1, 1, 1)
            else:
                current = datetime(current.year, current.month + 1, 1)
    
    elif chunk_size == 'week':
        while current <= end:
            chunk_end = min(current + timedelta(days=6), end)
            chunks.append((current.strftime("%Y-%m-%d"), chunk_end.strftime("%Y-%m-%d")))
            current = chunk_end + timedelta(days=1)
    
    elif chunk_size == 'day':
        while current <= end:
            chunks.append((current.strftime("%Y-%m-%d"), current.strftime("%Y-%m-%d")))
            current += timedelta(days=1)
    
    else:
        raise ValueError(f"Invalid chunk_size: {chunk_size}")
    
    return chunks


def get_days_in_range(start_date: str, end_date: str) -> List[str]:
    """
    Get list of days in date range
    
    Args:
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
    
    Returns:
        List of day strings ('01', '02', ..., '31')
    """
    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    
    days = set()
    current = start
    while current <= end:
        days.add(f"{current.day:02d}")
        current += timedelta(days=1)
    
    return sorted(list(days))


# ============================================================================
# DOWNLOAD WORKER FUNCTIONS
# ============================================================================

def download_pressure_levels(
    start_date: str,
    end_date: str,
    config: Dict,
    output_dir: str,
    logger_name: str = 'ERA5Downloader'
) -> Tuple[bool, str, str]:
    """
    Download pressure level data for a date range
    
    Args:
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
        config: Configuration dictionary
        output_dir: Output directory path
        logger_name: Name of logger to use
    
    Returns:
        Tuple of (success, message, output_file)
    """
    logger = logging.getLogger(logger_name)
    
    try:
        # Generate filename
        start_str = start_date.replace('-', '')
        end_str = end_date.replace('-', '')
        output_file = Path(output_dir) / 'pressure_levels' / f"era5_pl_{start_str}_{end_str}.grib"
        
        # Skip if file exists
        if output_file.exists() and config.get('skip_existing', True):
            logger.info(f"File exists, skipping: {output_file.name}")
            return True, "File already exists", str(output_file)
        
        logger.info(f"Downloading pressure levels: {start_date} to {end_date}")
        
        # Get days in range
        days = get_days_in_range(start_date, end_date)
        
        # Get unique years and months
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        years = sorted(list(set(d.strftime("%Y") for d in [start, end])))
        months = sorted(list(set(d.strftime("%m") for d in [start, end])))
        
        # Build request
        request = {
            'product_type': 'reanalysis',
            'format': config['format'],
            'variable': config['variables']['pressure_levels'],
            'pressure_level': config['pressure_levels'],
            'year': years,
            'month': months,
            'day': days,
            'time': config['times'],
            'area': config['area'],
        }
        
        # Add grid if specified
        if 'grid' in config and config['grid']:
            request['grid'] = config['grid']
        
        # Download
        c = cdsapi.Client()
        c.retrieve('reanalysis-era5-pressure-levels', request, str(output_file))
        
        logger.info(f"Successfully downloaded: {output_file.name}")
        return True, "Download successful", str(output_file)
        
    except Exception as e:
        error_msg = f"Error downloading {start_date} to {end_date}: {str(e)}"
        logger.error(error_msg)
        return False, error_msg, ""


def download_single_levels(
    start_date: str,
    end_date: str,
    config: Dict,
    output_dir: str,
    logger_name: str = 'ERA5Downloader'
) -> Tuple[bool, str, str]:
    """
    Download single level (surface) data for a date range
    
    Args:
        start_date: Start date (YYYY-MM-DD)
        end_date: End date (YYYY-MM-DD)
        config: Configuration dictionary
        output_dir: Output directory path
        logger_name: Name of logger to use
    
    Returns:
        Tuple of (success, message, output_file)
    """
    logger = logging.getLogger(logger_name)
    
    try:
        # Generate filename
        start_str = start_date.replace('-', '')
        end_str = end_date.replace('-', '')
        output_file = Path(output_dir) / 'single_levels' / f"era5_sl_{start_str}_{end_str}.grib"
        
        # Skip if file exists
        if output_file.exists() and config.get('skip_existing', True):
            logger.info(f"File exists, skipping: {output_file.name}")
            return True, "File already exists", str(output_file)
        
        logger.info(f"Downloading single levels: {start_date} to {end_date}")
        
        # Get days in range
        days = get_days_in_range(start_date, end_date)
        
        # Get unique years and months
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        years = sorted(list(set(d.strftime("%Y") for d in [start, end])))
        months = sorted(list(set(d.strftime("%m") for d in [start, end])))
        
        # Build request
        request = {
            'product_type': 'reanalysis',
            'format': config['format'],
            'variable': config['variables']['single_levels'],
            'year': years,
            'month': months,
            'day': days,
            'time': config['times'],
            'area': config['area'],
        }
        
        # Add grid if specified
        if 'grid' in config and config['grid']:
            request['grid'] = config['grid']
        
        # Download
        c = cdsapi.Client()
        c.retrieve('reanalysis-era5-single-levels', request, str(output_file))
        
        logger.info(f"Successfully downloaded: {output_file.name}")
        return True, "Download successful", str(output_file)
        
    except Exception as e:
        error_msg = f"Error downloading {start_date} to {end_date}: {str(e)}"
        logger.error(error_msg)
        return False, error_msg, ""


# ============================================================================
# PARALLEL DOWNLOAD ORCHESTRATOR
# ============================================================================

class ERA5ParallelDownloader:
    """Orchestrates parallel downloads of ERA5 data"""
    
    def __init__(self, config: ERA5Config, logger: logging.Logger):
        """
        Initialize parallel downloader
        
        Args:
            config: ERA5Config instance
            logger: Logger instance
        """
        self.config = config
        self.logger = logger
        self.results = {'success': [], 'failed': []}
    
    def download(self):
        """Execute parallel download of ERA5 data"""
        
        # Get configuration
        start_date = self.config.get('temporal', 'start_date')
        end_date = self.config.get('temporal', 'end_date')
        chunk_size = self.config.get('download', 'chunk_size')
        max_workers = self.config.get('download', 'max_workers')
        levels = self.config.get('download', 'levels')
        output_dir = self.config.get('output', 'base_dir')
        
        self.logger.info("="*70)
        self.logger.info("ERA5 PARALLEL DOWNLOAD STARTING")
        self.logger.info("="*70)
        self.logger.info(f"Period: {start_date} to {end_date}")
        self.logger.info(f"Chunk size: {chunk_size}")
        self.logger.info(f"Max workers: {max_workers}")
        self.logger.info(f"Levels: {', '.join(levels)}")
        self.logger.info("="*70)
        
        # Generate date chunks
        date_chunks = generate_date_chunks(start_date, end_date, chunk_size)
        self.logger.info(f"Generated {len(date_chunks)} date chunks for download")
        
        # Prepare download configuration
        download_config = {
            'format': self.config.get('output', 'format'),
            'variables': self.config.get('variables'),
            'pressure_levels': self.config.get('spatial', 'pressure_levels'),
            'times': self.config.get('temporal', 'times'),
            'area': self.config.get('spatial', 'area'),
            'grid': self.config.get('spatial', 'grid'),
            'skip_existing': self.config.get('download', 'skip_existing'),
        }
        
        # Download pressure levels
        if 'pressure' in levels:
            self.logger.info("\n" + "="*70)
            self.logger.info("DOWNLOADING PRESSURE LEVELS")
            self.logger.info("="*70)
            self._parallel_download(
                date_chunks,
                download_pressure_levels,
                download_config,
                output_dir,
                max_workers
            )
        
        # Download single levels
        if 'surface' in levels:
            self.logger.info("\n" + "="*70)
            self.logger.info("DOWNLOADING SINGLE LEVELS (SURFACE)")
            self.logger.info("="*70)
            self._parallel_download(
                date_chunks,
                download_single_levels,
                download_config,
                output_dir,
                max_workers
            )
        
        # Print summary
        self._print_summary()
    
    def _parallel_download(
        self,
        date_chunks: List[Tuple[str, str]],
        download_func: callable,
        config: Dict,
        output_dir: str,
        max_workers: int
    ):
        """Execute parallel downloads using ProcessPoolExecutor"""
        
        total_chunks = len(date_chunks)
        completed = 0
        
        with ProcessPoolExecutor(max_workers=max_workers) as executor:
            # Submit all tasks
            future_to_chunk = {
                executor.submit(
                    download_func,
                    start_date,
                    end_date,
                    config,
                    output_dir,
                    self.logger.name
                ): (start_date, end_date)
                for start_date, end_date in date_chunks
            }
            
            # Process completed tasks
            for future in as_completed(future_to_chunk):
                start_date, end_date = future_to_chunk[future]
                completed += 1
                
                try:
                    success, message, output_file = future.result()
                    
                    if success:
                        self.results['success'].append({
                            'dates': f"{start_date} to {end_date}",
                            'file': output_file
                        })
                        self.logger.info(f"[{completed}/{total_chunks}] SUCCESS: {start_date} to {end_date}")
                    else:
                        self.results['failed'].append({
                            'dates': f"{start_date} to {end_date}",
                            'error': message
                        })
                        self.logger.error(f"[{completed}/{total_chunks}] FAILED: {start_date} to {end_date}")
                        
                except Exception as e:
                    self.results['failed'].append({
                        'dates': f"{start_date} to {end_date}",
                        'error': str(e)
                    })
                    self.logger.error(f"[{completed}/{total_chunks}] EXCEPTION: {start_date} to {end_date} - {str(e)}")
    
    def _print_summary(self):
        """Print download summary"""
        
        total = len(self.results['success']) + len(self.results['failed'])
        success_count = len(self.results['success'])
        failed_count = len(self.results['failed'])
        
        self.logger.info("\n" + "="*70)
        self.logger.info("DOWNLOAD SUMMARY")
        self.logger.info("="*70)
        self.logger.info(f"Total downloads: {total}")
        self.logger.info(f"Successful: {success_count}")
        self.logger.info(f"Failed: {failed_count}")
        
        if failed_count > 0:
            self.logger.warning("\nFailed downloads:")
            for item in self.results['failed']:
                self.logger.warning(f"  - {item['dates']}: {item['error']}")
        
        self.logger.info("="*70)


# ============================================================================
# MAIN EXECUTION
# ============================================================================

def main():
    """Main execution function"""
    
    parser = argparse.ArgumentParser(
        description='ERA5 Parallel Downloader - Optimized for WRF/WPS',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Download using default config
  python era5_downloader.py -c config.yaml
  
  # Download with custom log level
  python era5_downloader.py -c config.yaml --log-level DEBUG
  
  # Dry run to test configuration
  python era5_downloader.py -c config.yaml --dry-run
        """
    )
    
    parser.add_argument(
        '-c', '--config',
        type=str,
        required=True,
        help='Path to YAML configuration file'
    )
    
    parser.add_argument(
        '--log-level',
        type=str,
        default='INFO',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        help='Logging level (default: INFO)'
    )
    
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Validate configuration without downloading'
    )
    
    args = parser.parse_args()
    
    try:
        # Load configuration
        config = ERA5Config(args.config)
        
        # Setup logging
        log_dir = Path(config.get('output', 'base_dir')) / 'logs'
        logger = setup_logging(str(log_dir), args.log_level)
        
        logger.info(f"Configuration loaded from: {args.config}")
        
        # Dry run
        if args.dry_run:
            logger.info("DRY RUN MODE - Configuration validated successfully")
            logger.info(f"Would download from {config.get('temporal', 'start_date')} to {config.get('temporal', 'end_date')}")
            logger.info(f"Output directory: {config.get('output', 'base_dir')}")
            return
        
        # Execute download
        downloader = ERA5ParallelDownloader(config, logger)
        downloader.download()
        
        logger.info("ERA5 download completed!")
        
    except Exception as e:
        print(f"ERROR: {str(e)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()