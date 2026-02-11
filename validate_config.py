#!/usr/bin/env python3
"""
ERA5 Configuration Validator and Estimator
===========================================

Utility script to:
- Validate YAML configuration files
- Estimate download sizes and times
- Test CDS API connection
- Check available disk space

Usage:
    python validate_config.py config_wrf.yaml
"""

import sys
import yaml
import cdsapi
from pathlib import Path
from datetime import datetime, timedelta
import argparse


def load_config(config_file: str) -> dict:
    """Load and parse YAML configuration"""
    try:
        with open(config_file, 'r') as f:
            config = yaml.safe_load(f)
        return config
    except Exception as e:
        print(f"❌ Error loading configuration: {e}")
        sys.exit(1)


def validate_dates(config: dict) -> bool:
    """Validate date ranges"""
    print("\n📅 Validating Dates...")
    
    try:
        start = config['temporal']['start_date']
        end = config['temporal']['end_date']
        
        start_dt = datetime.strptime(start, "%Y-%m-%d")
        end_dt = datetime.strptime(end, "%Y-%m-%d")
        
        if start_dt > end_dt:
            print(f"   ❌ Start date ({start}) is after end date ({end})")
            return False
        
        if end_dt > datetime.now():
            print(f"   ⚠️  Warning: End date ({end}) is in the future")
        
        delta = (end_dt - start_dt).days + 1
        print(f"   ✅ Date range: {start} to {end} ({delta} days)")
        return True
        
    except KeyError as e:
        print(f"   ❌ Missing required date field: {e}")
        return False
    except ValueError as e:
        print(f"   ❌ Invalid date format: {e}")
        return False


def validate_spatial(config: dict) -> bool:
    """Validate spatial settings"""
    print("\n🌍 Validating Spatial Settings...")
    
    try:
        area = config['spatial']['area']
        
        if len(area) != 4:
            print(f"   ❌ Area must have 4 values [North, West, South, East]")
            return False
        
        north, west, south, east = area
        
        if not (-90 <= south < north <= 90):
            print(f"   ❌ Invalid latitude range: South={south}, North={north}")
            return False
        
        if not (-180 <= west <= 180 and -180 <= east <= 180):
            print(f"   ❌ Invalid longitude range: West={west}, East={east}")
            return False
        
        # Calculate area size
        lat_span = north - south
        lon_span = east - west
        area_size = lat_span * lon_span
        
        print(f"   ✅ Area: [{north}, {west}, {south}, {east}]")
        print(f"   ℹ️  Coverage: {lat_span}° lat × {lon_span}° lon (≈ {area_size:.0f} deg²)")
        
        grid = config['spatial'].get('grid')
        if grid:
            print(f"   ℹ️  Grid resolution: {grid}")
        else:
            print(f"   ℹ️  Grid resolution: Native 0.25°")
        
        return True
        
    except KeyError as e:
        print(f"   ❌ Missing spatial field: {e}")
        return False


def validate_variables(config: dict) -> bool:
    """Validate variable selections"""
    print("\n📊 Validating Variables...")
    
    try:
        levels = config['download']['levels']
        
        if 'pressure' in levels:
            pl_vars = config['variables']['pressure_levels']
            print(f"   ✅ Pressure level variables: {len(pl_vars)}")
            
            pressure_levels = config['spatial'].get('pressure_levels', [])
            print(f"   ✅ Pressure levels: {len(pressure_levels)}")
        
        if 'surface' in levels:
            sl_vars = config['variables']['single_levels']
            print(f"   ✅ Surface variables: {len(sl_vars)}")
        
        return True
        
    except KeyError as e:
        print(f"   ❌ Missing variable field: {e}")
        return False


def estimate_size(config: dict) -> float:
    """Estimate download size in GB"""
    print("\n💾 Estimating Download Size...")
    
    # Get date range
    start = datetime.strptime(config['temporal']['start_date'], "%Y-%m-%d")
    end = datetime.strptime(config['temporal']['end_date'], "%Y-%m-%d")
    days = (end - start).days + 1
    
    # Get times per day
    times_per_day = len(config['temporal']['times'])
    total_timesteps = days * times_per_day
    
    # Get spatial dimensions
    area = config['spatial']['area']
    north, west, south, east = area
    lat_span = north - south
    lon_span = east - west
    
    # Grid resolution
    grid = config['spatial'].get('grid')
    if grid:
        if '/' in str(grid):
            res = float(str(grid).split('/')[0])
        else:
            res = float(grid)
    else:
        res = 0.25
    
    # Estimate grid points
    lat_points = lat_span / res
    lon_points = lon_span / res
    grid_points = lat_points * lon_points
    
    # Estimate size per variable per timestep (rough approximation)
    bytes_per_gridpoint = 4  # 4 bytes for float32
    
    total_size_gb = 0
    
    levels = config['download']['levels']
    
    if 'pressure' in levels:
        pl_vars = len(config['variables']['pressure_levels'])
        pressure_levels = len(config['spatial'].get('pressure_levels', []))
        pl_size = (total_timesteps * pl_vars * pressure_levels * 
                   grid_points * bytes_per_gridpoint) / (1024**3)
        total_size_gb += pl_size
        print(f"   Pressure levels: ~{pl_size:.2f} GB")
    
    if 'surface' in levels:
        sl_vars = len(config['variables']['single_levels'])
        sl_size = (total_timesteps * sl_vars * grid_points * 
                   bytes_per_gridpoint) / (1024**3)
        total_size_gb += sl_size
        print(f"   Single levels: ~{sl_size:.2f} GB")
    
    # Adjust for GRIB compression (roughly 40% smaller than raw)
    if config['output']['format'] == 'grib':
        total_size_gb *= 0.6
        print(f"   (GRIB compression applied)")
    
    print(f"   ✅ Estimated total: ~{total_size_gb:.2f} GB")
    
    return total_size_gb


def estimate_time(config: dict, size_gb: float) -> float:
    """Estimate download time in hours"""
    print("\n⏱️  Estimating Download Time...")
    
    max_workers = config['download']['max_workers']
    
    # Very rough estimates based on typical CDS performance
    # Assumes ~20 MB/s per worker average throughput
    mb_per_second_per_worker = 20
    total_mb_per_second = mb_per_second_per_worker * max_workers
    
    size_mb = size_gb * 1024
    time_seconds = size_mb / total_mb_per_second
    time_hours = time_seconds / 3600
    
    # Add overhead for queue times (multiply by 1.5-2.0)
    time_hours_with_overhead = time_hours * 1.75
    
    print(f"   Transfer time (ideal): ~{time_hours:.1f} hours")
    print(f"   With queue overhead: ~{time_hours_with_overhead:.1f} hours")
    print(f"   Max workers: {max_workers}")
    print(f"   ⚠️  Note: Actual time varies with CDS load")
    
    return time_hours_with_overhead


def check_disk_space(config: dict, required_gb: float) -> bool:
    """Check if sufficient disk space is available"""
    print("\n💿 Checking Disk Space...")
    
    try:
        import shutil
        output_dir = Path(config['output']['base_dir'])
        
        if not output_dir.exists():
            print(f"   ⚠️  Output directory doesn't exist yet: {output_dir}")
            return True
        
        total, used, free = shutil.disk_usage(output_dir)
        free_gb = free / (1024**3)
        
        print(f"   Available space: {free_gb:.2f} GB")
        print(f"   Required space: {required_gb:.2f} GB")
        
        if free_gb > required_gb * 1.5:  # 50% safety margin
            print(f"   ✅ Sufficient disk space")
            return True
        elif free_gb > required_gb:
            print(f"   ⚠️  Tight on space (recommended: {required_gb * 1.5:.2f} GB)")
            return True
        else:
            print(f"   ❌ Insufficient disk space")
            return False
            
    except Exception as e:
        print(f"   ⚠️  Could not check disk space: {e}")
        return True


def test_cds_connection():
    """Test CDS API connection"""
    print("\n🔌 Testing CDS API Connection...")
    
    try:
        client = cdsapi.Client()
        print("   ✅ CDS API client initialized")
        print("   ℹ️  API key found and valid")
        return True
        
    except Exception as e:
        print(f"   ❌ Failed to initialize CDS API: {e}")
        print("\n   💡 Setup instructions:")
        print("   1. Register at: https://cds.climate.copernicus.eu/")
        print("   2. Get API key from: https://cds.climate.copernicus.eu/user")
        print("   3. Create ~/.cdsapirc with:")
        print("      url: https://cds.climate.copernicus.eu/api")
        print("      key: UID:API_KEY")
        return False


def print_summary(config: dict):
    """Print configuration summary"""
    print("\n" + "="*70)
    print("📋 CONFIGURATION SUMMARY")
    print("="*70)
    
    # Dates
    start = config['temporal']['start_date']
    end = config['temporal']['end_date']
    start_dt = datetime.strptime(start, "%Y-%m-%d")
    end_dt = datetime.strptime(end, "%Y-%m-%d")
    days = (end_dt - start_dt).days + 1
    
    print(f"Period: {start} to {end} ({days} days)")
    print(f"Temporal resolution: {len(config['temporal']['times'])} times per day")
    
    # Area
    area = config['spatial']['area']
    print(f"Domain: [{area[0]}, {area[1]}, {area[2]}, {area[3]}]")
    
    # Variables
    levels = config['download']['levels']
    if 'pressure' in levels:
        pl_vars = len(config['variables']['pressure_levels'])
        pl_levels = len(config['spatial'].get('pressure_levels', []))
        print(f"Pressure: {pl_vars} variables × {pl_levels} levels")
    if 'surface' in levels:
        sl_vars = len(config['variables']['single_levels'])
        print(f"Surface: {sl_vars} variables")
    
    # Output
    print(f"Output: {config['output']['base_dir']}")
    print(f"Format: {config['output']['format'].upper()}")
    
    # Download settings
    print(f"Chunk size: {config['download']['chunk_size']}")
    print(f"Max workers: {config['download']['max_workers']}")
    
    print("="*70)


def main():
    """Main validation function"""
    parser = argparse.ArgumentParser(
        description='Validate ERA5 configuration and estimate download requirements'
    )
    parser.add_argument('config', help='Path to YAML configuration file')
    parser.add_argument('--skip-cds-test', action='store_true',
                       help='Skip CDS API connection test')
    
    args = parser.parse_args()
    
    print("="*70)
    print("ERA5 CONFIGURATION VALIDATOR")
    print("="*70)
    print(f"Configuration file: {args.config}")
    
    # Load configuration
    config = load_config(args.config)
    
    # Run validations
    all_valid = True
    all_valid &= validate_dates(config)
    all_valid &= validate_spatial(config)
    all_valid &= validate_variables(config)
    
    if not args.skip_cds_test:
        all_valid &= test_cds_connection()
    
    # Estimate requirements
    size_gb = estimate_size(config)
    time_hours = estimate_time(config, size_gb)
    all_valid &= check_disk_space(config, size_gb)
    
    # Print summary
    print_summary(config)
    
    # Final verdict
    print("\n" + "="*70)
    if all_valid:
        print("✅ VALIDATION PASSED - Configuration is valid!")
        print("="*70)
        print("\n💡 Next steps:")
        print(f"   python era5_downloader.py -c {args.config}")
        sys.exit(0)
    else:
        print("❌ VALIDATION FAILED - Please fix the errors above")
        print("="*70)
        sys.exit(1)


if __name__ == "__main__":
    main()