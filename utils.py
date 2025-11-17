"""
Utility functions for PDF processing and analysis.
Shared functions to eliminate redundancy across the codebase.
"""

import os
import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple, Any, Optional
from dataclasses import dataclass, asdict

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class ImageInfo:
    """Data class for storing image information with context."""
    page_num: int
    image_id: str
    bbox: Tuple[float, float, float, float]  # x0, y0, x1, y1
    file_path: str
    context_before: str = ""
    context_after: str = ""
    nearby_tables: List[str] = None
    
    def __post_init__(self):
        if self.nearby_tables is None:
            self.nearby_tables = []

@dataclass
class TableInfo:
    """Data class for storing table information."""
    page_num: int
    table_id: str
    bbox: Tuple[float, float, float, float]
    data: List[List[str]]
    csv_path: str = ""

@dataclass
class ContentBlock:
    """Data class for sequential content analysis."""
    type: str  # 'text', 'image', 'table'
    page_num: int
    bbox: Tuple[float, float, float, float]
    content: Any
    order: int

def setup_output_directories(base_path: str) -> Dict[str, str]:
    """
    Create output directories for extracted content.
    Only creates directories that will actually be used.
    
    Args:
        base_path: Base directory path for outputs
        
    Returns:
        Dictionary with directory paths
    """
    directories = {
        'base': base_path,
        'images': os.path.join(base_path, 'images'),
        'tables': os.path.join(base_path, 'tables'),
        'text': os.path.join(base_path, 'text'),
        'analysis': os.path.join(base_path, 'analysis')
    }
    
    # Only create the base directory initially
    Path(base_path).mkdir(parents=True, exist_ok=True)
    
    return directories

def ensure_directory_exists(dir_path: str) -> None:
    """
    Create directory only when needed.
    
    Args:
        dir_path: Directory path to create
    """
    Path(dir_path).mkdir(parents=True, exist_ok=True)

def save_json(data: Any, file_path: str) -> None:
    """
    Save data to JSON file with proper error handling.
    
    Args:
        data: Data to save
        file_path: Path to save the JSON file
    """
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            if hasattr(data, '__dict__') or isinstance(data, list) and data and hasattr(data[0], '__dict__'):
                # Handle dataclass objects
                if isinstance(data, list):
                    json_data = [asdict(item) if hasattr(item, '__dict__') else item for item in data]
                else:
                    json_data = asdict(data) if hasattr(data, '__dict__') else data
                json.dump(json_data, f, indent=2, ensure_ascii=False)
            else:
                json.dump(data, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved JSON data to: {file_path}")
    except Exception as e:
        logger.error(f"Error saving JSON to {file_path}: {e}")
        raise

def load_json(file_path: str) -> Any:
    """
    Load data from JSON file with error handling.
    
    Args:
        file_path: Path to the JSON file
        
    Returns:
        Loaded data
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        logger.info(f"Loaded JSON data from: {file_path}")
        return data
    except FileNotFoundError:
        logger.error(f"JSON file not found: {file_path}")
        return None
    except Exception as e:
        logger.error(f"Error loading JSON from {file_path}: {e}")
        raise

def calculate_reading_order(bbox: Tuple[float, float, float, float], page_num: int) -> float:
    """
    Calculate reading order based on position (top-to-bottom, left-to-right).
    
    Args:
        bbox: Bounding box (x0, y0, x1, y1)
        page_num: Page number
        
    Returns:
        Reading order score
    """
    x0, y0, x1, y1 = bbox
    # Primary sort by page, secondary by y-position (top first), tertiary by x-position (left first)
    return page_num * 10000 + y0 * 100 + x0

def get_text_context(text_blocks: List[Dict], target_bbox: Tuple[float, float, float, float], 
                    context_chars: int = 200) -> Tuple[str, str]:
    """
    Get text context before and after a target bounding box.
    
    Args:
        text_blocks: List of text blocks with bbox and content
        target_bbox: Target bounding box
        context_chars: Number of characters for context
        
    Returns:
        Tuple of (context_before, context_after)
    """
    target_y = target_bbox[1]  # y0 coordinate
    
    before_blocks = []
    after_blocks = []
    
    for block in text_blocks:
        if 'bbox' in block and 'text' in block:
            block_y = block['bbox'][1]
            if block_y < target_y:
                before_blocks.append((block_y, block['text']))
            elif block_y > target_bbox[3]:  # y1 coordinate
                after_blocks.append((block_y, block['text']))
    
    # Sort and get context
    before_blocks.sort(key=lambda x: x[0], reverse=True)  # Closest first
    after_blocks.sort(key=lambda x: x[0])  # Closest first
    
    context_before = ' '.join([text for _, text in before_blocks[:3]])[-context_chars:]
    context_after = ' '.join([text for _, text in after_blocks[:3]])[:context_chars]
    
    return context_before.strip(), context_after.strip()

def find_nearby_tables(tables: List[Dict], target_bbox: Tuple[float, float, float, float], 
                      proximity_threshold: float = 100) -> List[str]:
    """
    Find tables near a target bounding box.
    
    Args:
        tables: List of table dictionaries
        target_bbox: Target bounding box
        proximity_threshold: Distance threshold for "nearby"
        
    Returns:
        List of nearby table IDs
    """
    nearby_tables = []
    target_center_y = (target_bbox[1] + target_bbox[3]) / 2
    
    for table in tables:
        if 'bbox' in table and 'id' in table:
            table_center_y = (table['bbox'][1] + table['bbox'][3]) / 2
            distance = abs(target_center_y - table_center_y)
            
            if distance <= proximity_threshold:
                nearby_tables.append(table['id'])
    
    return nearby_tables

def validate_file_path(file_path: str, extensions: List[str] = None) -> bool:
    """
    Validate if file exists and has correct extension.
    
    Args:
        file_path: Path to validate
        extensions: List of allowed extensions (e.g., ['.pdf'])
        
    Returns:
        True if valid, False otherwise
    """
    if not os.path.exists(file_path):
        logger.error(f"File does not exist: {file_path}")
        return False
    
    if extensions:
        file_ext = os.path.splitext(file_path)[1].lower()
        if file_ext not in extensions:
            logger.error(f"Invalid file extension. Expected {extensions}, got {file_ext}")
            return False
    
    return True

def format_file_size(size_bytes: int) -> str:
    """
    Format file size in human-readable format.
    
    Args:
        size_bytes: Size in bytes
        
    Returns:
        Formatted size string
    """
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size_bytes < 1024.0:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024.0
    return f"{size_bytes:.1f} TB"

def create_analysis_prompt(image_info: ImageInfo, content_blocks: List[ContentBlock] = None) -> str:
    """
    Create a comprehensive analysis prompt for an image with context.
    
    Args:
        image_info: Image information with context
        content_blocks: Optional list of content blocks for additional context
        
    Returns:
        Formatted analysis prompt
    """
    prompt = f"""Please analyze the image: {image_info.image_id} from page {image_info.page_num}

CONTEXT INFORMATION:
==================
Text appearing BEFORE this image:
"{image_info.context_before}"

Text appearing AFTER this image:
"{image_info.context_after}"

Nearby tables on the same page:
{', '.join(image_info.nearby_tables) if image_info.nearby_tables else 'None'}
"""

    if content_blocks:
        # Add content blocks context
        before_blocks = [b for b in content_blocks if b.page_num <= image_info.page_num and b.order < image_info.page_num * 1000]
        after_blocks = [b for b in content_blocks if b.page_num >= image_info.page_num and b.order > image_info.page_num * 1000]
        
        if before_blocks:
            prompt += "\nContent blocks appearing BEFORE this image:\n"
            prompt += "-------------------------------------------\n"
            for block in before_blocks[-3:]:  # Last 3 blocks
                prompt += f"{block.type.title()}: {str(block.content)[:100]}...\n"
        
        if after_blocks:
            prompt += "\nContent blocks appearing AFTER this image:\n"
            prompt += "------------------------------------------\n"
            for block in after_blocks[:3]:  # First 3 blocks
                prompt += f"{block.type.title()}: {str(block.content)[:100]}...\n"

    prompt += """
ANALYSIS QUESTIONS:
==================
1. What type of content does this image contain? (diagram, chart, photo, illustration, etc.)
2. What is the main subject or purpose of this image?
3. How does this image relate to the surrounding text and context?
4. Are there any data, numbers, or key information visible in the image?
5. Does this image support, illustrate, or contradict the nearby text content?
6. What insights or conclusions can be drawn from this image in context?

Please provide a comprehensive analysis addressing these points."""

    return prompt