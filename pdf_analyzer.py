"""
Unified PDF Analyzer - Clean, modular architecture for PDF processing and analysis.
Combines text, table, and image extraction with contextual analysis capabilities.
"""

import fitz  # PyMuPDF
import pdfplumber
import pandas as pd
import os
from pathlib import Path
from typing import Dict, List, Tuple, Any, Optional
import logging

from utils import (
    ImageInfo, TableInfo, ContentBlock,
    setup_output_directories, save_json, load_json,
    calculate_reading_order, get_text_context, find_nearby_tables,
    validate_file_path, create_analysis_prompt, ensure_directory_exists
)

logger = logging.getLogger(__name__)

class PDFAnalyzer:
    """
    Unified PDF analyzer for comprehensive document processing.
    Handles text, table, and image extraction with contextual analysis.
    """
    
    def __init__(self, pdf_path: str, output_dir: str = None):
        """
        Initialize the PDF analyzer.
        
        Args:
            pdf_path: Path to the PDF file
            output_dir: Output directory (auto-generated if None)
        """
        if not validate_file_path(pdf_path, ['.pdf']):
            raise ValueError(f"Invalid PDF file: {pdf_path}")
        
        self.pdf_path = pdf_path
        self.pdf_name = Path(pdf_path).stem
        
        # Setup output directories
        if output_dir is None:
            output_dir = f"{self.pdf_name}_extracted"
        
        self.directories = setup_output_directories(output_dir)
        self.output_dir = output_dir
        
        # Initialize storage
        self.structure_info = {}
        self.images_info = []
        self.tables_info = []
        self.content_blocks = []
        
        logger.info(f"Initialized PDF analyzer for: {pdf_path}")
    
    def scan_structure(self) -> Dict[str, Any]:
        """
        Scan PDF structure to identify images, tables, and text blocks.
        
        Returns:
            Dictionary with structure information
        """
        logger.info(f"Scanning PDF structure: {self.pdf_path}")
        
        structure_info = {
            "pdf_path": self.pdf_path,
            "total_pages": 0,
            "pages": []
        }
        
        try:
            # Open PDF with both libraries
            fitz_doc = fitz.open(self.pdf_path)
            
            with pdfplumber.open(self.pdf_path) as plumber_pdf:
                structure_info["total_pages"] = len(plumber_pdf.pages)
                
                for page_num in range(len(plumber_pdf.pages)):
                    fitz_page = fitz_doc[page_num]
                    plumber_page = plumber_pdf.pages[page_num]
                    
                    page_info = {
                        "page_num": page_num + 1,
                        "images": [],
                        "tables": [],
                        "text_blocks": []
                    }
                    
                    # Enhanced image detection using multiple methods
                    detected_images = []
                    
                    # Method 1: Standard image detection
                    image_list = fitz_page.get_images(full=True)
                    for img_index, img in enumerate(image_list):
                        try:
                            img_bbox = fitz_page.get_image_bbox(img[0])
                            detected_images.append({
                                "id": f"page_{page_num+1}_img_{len(detected_images)+1}",
                                "bbox": tuple(img_bbox),
                                "xref": img[0],
                                "method": "standard"
                            })
                        except Exception as e:
                            logger.warning(f"Could not get bbox for image {img_index+1} on page {page_num+1}: {e}")
                    
                    # Method 2: Text block image detection (inline images)
                    blocks = fitz_page.get_text("dict")["blocks"]
                    for block_index, block in enumerate(blocks):
                        if "image" in block:
                            bbox = block["bbox"]
                            # Check if this image is already detected or contained within another
                            is_duplicate = self._is_duplicate_or_contained_image(bbox, detected_images)
                            if not is_duplicate:
                                detected_images.append({
                                    "id": f"page_{page_num+1}_img_{len(detected_images)+1}",
                                    "bbox": tuple(bbox),
                                    "xref": None,
                                    "method": "text_block"
                                })
                    
                    # Method 3: Smart drawing/vector graphics detection
                    # Detects diagrams, charts, and vector graphics while avoiding text sections
                    drawings = fitz_page.get_drawings()
                    if drawings:
                        page_width = fitz_page.rect.width
                        page_height = fitz_page.rect.height
                        page_area = page_width * page_height
                        
                        for draw_index, drawing in enumerate(drawings):
                            if drawing.get("rect"):
                                bbox = drawing["rect"]
                                width = bbox[2] - bbox[0]
                                height = bbox[3] - bbox[1]
                                area = width * height
                                
                                # Smart filtering criteria for real diagrams/graphics
                                if self._is_likely_diagram(bbox, page_width, page_height, area, page_area):
                                    # Check for duplicates and containment
                                    is_duplicate = self._is_duplicate_or_contained_image(bbox, detected_images)
                                    if not is_duplicate:
                                        detected_images.append({
                                            "id": f"page_{page_num+1}_img_{len(detected_images)+1}",
                                            "bbox": tuple(bbox),
                                            "xref": None,
                                            "method": "drawing"
                                        })
                    
                    # Method 4: Annotation-based image detection
                    annotations = fitz_page.annots()
                    for annot in annotations:
                        if annot.type[1] in ["Image", "Stamp", "FileAttachment"]:
                            bbox = annot.rect
                            is_duplicate = self._is_duplicate_or_contained_image(bbox, detected_images)
                            if not is_duplicate:
                                detected_images.append({
                                    "id": f"page_{page_num+1}_img_{len(detected_images)+1}",
                                    "bbox": tuple(bbox),
                                    "xref": None,
                                    "method": "annotation"
                                })
                    
                    # Method 5: Caption-based image detection
                    # Look for figure captions and try to find associated images
                    caption_images = self._detect_images_by_captions(fitz_page, page_num + 1)
                    for caption_img in caption_images:
                        is_duplicate = self._is_duplicate_or_contained_image(caption_img["bbox"], detected_images)
                        if not is_duplicate:
                            detected_images.append(caption_img)
                    
                    # Filter out images that are contained within larger images
                    filtered_images = self._filter_contained_images(detected_images)
                    page_info["images"] = filtered_images
                    
                    # Detect tables using pdfplumber
                    tables = plumber_page.find_tables()
                    for table_index, table in enumerate(tables):
                        if table.bbox:
                            page_info["tables"].append({
                                "id": f"page_{page_num+1}_table_{table_index+1}",
                                "bbox": table.bbox,
                                "rows": len(table.extract()) if table.extract() else 0
                            })
                    
                    # Extract text blocks
                    text_blocks = fitz_page.get_text("dict")["blocks"]
                    for block_index, block in enumerate(text_blocks):
                        if "lines" in block:  # Text block
                            text_content = ""
                            for line in block["lines"]:
                                for span in line["spans"]:
                                    text_content += span["text"] + " "
                            
                            if text_content.strip():
                                page_info["text_blocks"].append({
                                    "id": f"page_{page_num+1}_text_{block_index+1}",
                                    "bbox": tuple(block["bbox"]),
                                    "text": text_content.strip()
                                })
                    
                    structure_info["pages"].append(page_info)
            
            fitz_doc.close()
            
            # Save structure info
            structure_file = os.path.join(self.output_dir, "structure_info.json")
            save_json(structure_info, structure_file)
            
            self.structure_info = structure_info
            logger.info(f"Structure scan complete: {sum(len(p['images']) for p in structure_info['pages'])} images, "
                       f"{sum(len(p['tables']) for p in structure_info['pages'])} tables")
            
            return structure_info
            
        except Exception as e:
            logger.error(f"Error scanning PDF structure: {e}")
            raise
    
    def extract_images(self) -> List[ImageInfo]:
        """
        Extract images with contextual information.
        
        Returns:
            List of ImageInfo objects
        """
        if not self.structure_info:
            raise ValueError("Must scan structure first")
        
        logger.info("Extracting images with context mapping...")
        images_info = []
        
        try:
            fitz_doc = fitz.open(self.pdf_path)
            
            for page_info in self.structure_info["pages"]:
                page_num = page_info["page_num"] - 1  # 0-indexed for fitz
                fitz_page = fitz_doc[page_num]
                
                for img_data in page_info["images"]:
                    try:
                        # Handle different image types based on detection method
                        if img_data.get("method") == "standard" and img_data.get("xref"):
                            # Standard embedded image
                            pix = fitz.Pixmap(fitz_doc, img_data["xref"])
                            if pix.n - pix.alpha < 4:  # GRAY or RGB
                                # Ensure images directory exists
                                ensure_directory_exists(self.directories['images'])
                                img_filename = f"{img_data['id']}.png"
                                img_path = os.path.join(self.directories['images'], img_filename)
                                pix.save(img_path)
                                
                                # Get context
                                context_before, context_after = get_text_context(
                                    page_info["text_blocks"], img_data["bbox"]
                                )
                                
                                # Find nearby tables
                                nearby_tables = find_nearby_tables(
                                    page_info["tables"], img_data["bbox"]
                                )
                                
                                image_info = ImageInfo(
                                    page_num=page_info["page_num"],
                                    image_id=img_data["id"],
                                    bbox=img_data["bbox"],
                                    file_path=img_path,
                                    context_before=context_before,
                                    context_after=context_after,
                                    nearby_tables=nearby_tables
                                )
                                
                                images_info.append(image_info)
                                logger.debug(f"Extracted standard image: {img_data['id']}")
                            
                            pix = None  # Clean up
                        
                        elif img_data.get("method") in ["text_block", "drawing", "annotation", "caption_based"]:
                            # For non-standard images, create a screenshot of the area
                            bbox = img_data["bbox"]
                            # Create a clip rectangle
                            clip_rect = fitz.Rect(bbox[0], bbox[1], bbox[2], bbox[3])
                            
                            # Get pixmap of the clipped area
                            mat = fitz.Matrix(2.0, 2.0)  # 2x zoom for better quality
                            pix = fitz_page.get_pixmap(matrix=mat, clip=clip_rect)
                            
                            # Enhanced validation for meaningful images
                            if (pix.width > 10 and pix.height > 10 and 
                                self._is_meaningful_image(pix, bbox)):  # Additional validation
                                # Ensure images directory exists
                                ensure_directory_exists(self.directories['images'])
                                img_filename = f"{img_data['id']}.png"
                                img_path = os.path.join(self.directories['images'], img_filename)
                                pix.save(img_path)
                                
                                # Get context
                                context_before, context_after = get_text_context(
                                    page_info["text_blocks"], img_data["bbox"]
                                )
                                
                                # Find nearby tables
                                nearby_tables = find_nearby_tables(
                                    page_info["tables"], img_data["bbox"]
                                )
                                
                                image_info = ImageInfo(
                                    page_num=page_info["page_num"],
                                    image_id=img_data["id"],
                                    bbox=img_data["bbox"],
                                    file_path=img_path,
                                    context_before=context_before,
                                    context_after=context_after,
                                    nearby_tables=nearby_tables
                                )
                                
                                images_info.append(image_info)
                                logger.debug(f"Extracted {img_data['method']} image: {img_data['id']}")
                            else:
                                logger.debug(f"Skipped low-quality image: {img_data['id']} (size: {pix.width}x{pix.height})")
                            
                            pix = None  # Clean up
                        
                    except Exception as e:
                        logger.warning(f"Could not extract image {img_data['id']}: {e}")
            
            fitz_doc.close()
            
            # Save images metadata
            metadata_file = os.path.join(self.output_dir, "images_metadata.json")
            save_json(images_info, metadata_file)
            
            self.images_info = images_info
            logger.info(f"Extracted {len(images_info)} images with context")
            
            return images_info
            
        except Exception as e:
            logger.error(f"Error extracting images: {e}")
            raise
    
    def extract_tables(self) -> List[TableInfo]:
        """
        Extract tables with structure preservation.
        
        Returns:
            List of TableInfo objects
        """
        if not self.structure_info:
            raise ValueError("Must scan structure first")
        
        logger.info("Extracting tables with structure preservation...")
        tables_info = []
        
        try:
            with pdfplumber.open(self.pdf_path) as pdf:
                for page_info in self.structure_info["pages"]:
                    page_num = page_info["page_num"] - 1  # 0-indexed
                    page = pdf.pages[page_num]
                    
                    tables = page.find_tables()
                    for table_index, table in enumerate(tables):
                        try:
                            table_data = table.extract()
                            if table_data and self._is_valid_table(table_data):
                                table_id = f"page_{page_info['page_num']}_table_{table_index+1}"
                                
                                # Clean and validate table data
                                cleaned_data = self._clean_table_data(table_data)
                                
                                # Save as CSV
                                csv_filename = f"{table_id}.csv"
                                # Ensure tables directory exists
                                ensure_directory_exists(self.directories['tables'])
                                csv_path = os.path.join(self.directories['tables'], csv_filename)
                                
                                # Create DataFrame with proper column handling
                                if len(cleaned_data) > 1:
                                    # Use first row as headers if it contains valid data
                                    headers = cleaned_data[0] if self._has_valid_headers(cleaned_data[0]) else None
                                    data_rows = cleaned_data[1:] if headers else cleaned_data
                                    
                                    df = pd.DataFrame(data_rows, columns=headers)
                                else:
                                    df = pd.DataFrame(cleaned_data)
                                
                                df.to_csv(csv_path, index=False)
                                
                                table_info = TableInfo(
                                    page_num=page_info["page_num"],
                                    table_id=table_id,
                                    bbox=table.bbox,
                                    data=cleaned_data,
                                    csv_path=csv_path
                                )
                                
                                tables_info.append(table_info)
                                logger.debug(f"Extracted table: {table_id} with {len(df.columns)} columns and {len(df)} rows")
                            else:
                                logger.debug(f"Skipped invalid table {table_index+1} on page {page_info['page_num']}")
                        
                        except Exception as e:
                            logger.warning(f"Could not extract table {table_index+1} on page {page_info['page_num']}: {e}")
            
            # Save tables metadata
            metadata_file = os.path.join(self.output_dir, "tables_metadata.json")
            save_json(tables_info, metadata_file)
            
            self.tables_info = tables_info
            logger.info(f"Extracted {len(tables_info)} tables")
            
            return tables_info
        
        except Exception as e:
            logger.error(f"Error extracting tables: {e}")
            raise
    
    def _is_valid_table(self, table_data: List[List]) -> bool:
        """
        Validate if extracted table data represents a meaningful table.
        
        Args:
            table_data: Raw table data from pdfplumber
            
        Returns:
            bool: True if table appears to be valid
        """
        if not table_data or len(table_data) < 2:
            return False
        
        # Count non-empty cells and analyze structure
        total_cells = 0
        non_empty_cells = 0
        max_cols = 0
        consistent_cols = True
        
        for row in table_data:
            if row:  # Skip None rows
                row_cols = len([cell for cell in row if cell is not None])
                max_cols = max(max_cols, row_cols)
                
                for cell in row:
                    total_cells += 1
                    if cell and str(cell).strip():
                        non_empty_cells += 1
        
        # Stricter validation criteria
        if total_cells == 0 or max_cols < 2:
            return False
        
        # Check if it's likely just a text block (single column with long text)
        if max_cols == 1:
            # If single column, check if content looks like paragraph text
            for row in table_data:
                if row and row[0]:
                    text = str(row[0]).strip()
                    # If text is very long or contains multiple sentences, likely not a table
                    if len(text) > 100 or text.count('.') > 2 or text.count('\n') > 2:
                        return False
        
        # Require at least 50% of cells to have content (stricter than before)
        content_ratio = non_empty_cells / total_cells
        if content_ratio < 0.5:
            return False
        
        # Additional check: ensure it's not just a title/header block
        if len(table_data) == 2 and max_cols <= 2:
            # Check if this looks like a title-description pair rather than a table
            first_row = table_data[0] if table_data[0] else []
            second_row = table_data[1] if table_data[1] else []
            
            if (len(first_row) == 1 and len(second_row) == 1 and 
                first_row[0] and second_row[0]):
                first_text = str(first_row[0]).strip()
                second_text = str(second_row[0]).strip()
                
                # If first row is short (likely title) and second is long (likely description)
                if len(first_text) < 50 and len(second_text) > 50:
                    return False
        
        return True
    
    def _clean_table_data(self, table_data: List[List]) -> List[List]:
        """
        Clean and normalize table data.
        
        Args:
            table_data: Raw table data
            
        Returns:
            List[List]: Cleaned table data
        """
        cleaned = []
        
        for row in table_data:
            if row is not None:
                # Clean each cell
                cleaned_row = []
                for cell in row:
                    if cell is None:
                        cleaned_row.append("")
                    else:
                        # Convert to string and strip whitespace
                        cleaned_cell = str(cell).strip()
                        cleaned_row.append(cleaned_cell)
                cleaned.append(cleaned_row)
        
        return cleaned
    
    def _has_valid_headers(self, first_row: List) -> bool:
        """
        Check if the first row contains valid headers.
        
        Args:
            first_row: First row of table data
            
        Returns:
            bool: True if row appears to contain headers
        """
        if not first_row:
            return False
        
        # Count non-empty cells in first row
        non_empty = sum(1 for cell in first_row if cell and str(cell).strip())
        
        # Require at least 2 non-empty headers and at least 50% of cells filled
        return non_empty >= 2 and (non_empty / len(first_row)) >= 0.5
    
    def extract_full_text(self) -> str:
        """
        Extract complete text content with image references in proper sequence.
        
        Returns:
            str: Full text content with image placeholders
        """
        if not self.structure_info:
            raise ValueError("Must scan structure first")
        
        logger.info("Extracting full text with image references...")
        full_text_parts = []
        
        try:
            for page_info in self.structure_info["pages"]:
                page_num = page_info["page_num"]
                
                # Collect all content elements for this page
                page_elements = []
                
                # Add text blocks
                for text_block in page_info["text_blocks"]:
                    page_elements.append({
                        'type': 'text',
                        'bbox': text_block["bbox"],
                        'content': text_block["text"],
                        'order': calculate_reading_order(text_block["bbox"], page_num)
                    })
                
                # Add image placeholders
                for img_data in page_info["images"]:
                    page_elements.append({
                        'type': 'image',
                        'bbox': img_data["bbox"],
                        'content': f"[IMAGE: {img_data['id']}]",
                        'order': calculate_reading_order(img_data["bbox"], page_num)
                    })
                
                # Add table placeholders (only for valid tables)
                for table_data in page_info["tables"]:
                    page_elements.append({
                        'type': 'table',
                        'bbox': table_data["bbox"],
                        'content': f"[TABLE: {table_data['id']}]",
                        'order': calculate_reading_order(table_data["bbox"], page_num)
                    })
                
                # Sort elements by reading order
                page_elements.sort(key=lambda x: x['order'])
                
                # Add page header
                if page_num > 1:  # Don't add for first page
                    full_text_parts.append(f"\n\n--- Page {page_num} ---\n")
                
                # Add sorted content
                for element in page_elements:
                    if element['type'] == 'text':
                        full_text_parts.append(element['content'])
                        full_text_parts.append('\n\n')
                    else:  # image or table placeholder
                        full_text_parts.append(element['content'])
                        full_text_parts.append('\n\n')
            
            # Join all parts and clean up
            full_text = ''.join(full_text_parts)
            
            # Enhanced text cleanup for better readability
            full_text = self._clean_text_formatting(full_text)
            
            # Save full text to file
            text_dir = self.directories.get('text', os.path.join(self.output_dir, 'text'))
            ensure_directory_exists(text_dir)
            text_file = os.path.join(text_dir, 'full_text.txt')
            
            with open(text_file, 'w', encoding='utf-8') as f:
                f.write(full_text)
            
            logger.info(f"Full text extracted and saved to: {text_file}")
            return full_text
            
        except Exception as e:
            logger.error(f"Error extracting full text: {e}")
            raise
    
    def create_sequential_analysis(self) -> List[ContentBlock]:
        """
        Create sequential content analysis combining all extracted elements.
        
        Returns:
            List of ContentBlock objects in reading order
        """
        logger.info("Creating sequential content analysis...")
        content_blocks = []
        
        try:
            # Add text blocks
            for page_info in self.structure_info["pages"]:
                for text_block in page_info["text_blocks"]:
                    order = calculate_reading_order(text_block["bbox"], page_info["page_num"])
                    content_blocks.append(ContentBlock(
                        type="text",
                        page_num=page_info["page_num"],
                        bbox=text_block["bbox"],
                        content=text_block["text"],
                        order=order
                    ))
            
            # Add images
            for image_info in self.images_info:
                order = calculate_reading_order(image_info.bbox, image_info.page_num)
                content_blocks.append(ContentBlock(
                    type="image",
                    page_num=image_info.page_num,
                    bbox=image_info.bbox,
                    content=image_info.image_id,
                    order=order
                ))
            
            # Add tables
            for table_info in self.tables_info:
                order = calculate_reading_order(table_info.bbox, table_info.page_num)
                content_blocks.append(ContentBlock(
                    type="table",
                    page_num=table_info.page_num,
                    bbox=table_info.bbox,
                    content=f"{table_info.table_id} ({len(table_info.data)} rows)",
                    order=order
                ))
            
            # Sort by reading order
            content_blocks.sort(key=lambda x: x.order)
            
            # Save analysis report
            analysis_file = os.path.join(self.output_dir, "sequential_analysis.json")
            save_json(content_blocks, analysis_file)
            
            self.content_blocks = content_blocks
            logger.info(f"Created sequential analysis with {len(content_blocks)} content blocks")
            
            return content_blocks
            
        except Exception as e:
            logger.error(f"Error creating sequential analysis: {e}")
            raise
    
    def get_image_analysis_prompts(self) -> Dict[str, str]:
        """
        Generate analysis prompts for all extracted images.
        
        Returns:
            Dictionary mapping image IDs to analysis prompts
        """
        if not self.images_info:
            logger.info("No images extracted - skipping analysis prompts generation")
            return {}
        
        prompts = {}
        for image_info in self.images_info:
            prompt = create_analysis_prompt(image_info, self.content_blocks)
            prompts[image_info.image_id] = prompt
        
        # Save prompts only if there are any
        if prompts:
            # Ensure analysis directory exists
            ensure_directory_exists(self.directories['analysis'])
            prompts_file = os.path.join(self.directories['analysis'], "image_analysis_prompts.json")
            save_json(prompts, prompts_file)
        
        return prompts
    
    def process_complete(self) -> Dict[str, Any]:
        """
        Complete PDF processing pipeline.
        
        Returns:
            Summary of processing results
        """
        logger.info(f"Starting complete PDF processing: {self.pdf_path}")
        
        try:
            # Step 1: Scan structure
            structure_info = self.scan_structure()
            
            # Step 2: Extract images
            images_info = self.extract_images()
            
            # Step 3: Extract tables
            tables_info = self.extract_tables()
            
            # Step 4: Extract full text
            full_text = self.extract_full_text()
            
            # Step 5: Create sequential analysis
            content_blocks = self.create_sequential_analysis()
            
            # Step 6: Generate analysis prompts
            analysis_prompts = self.get_image_analysis_prompts()
            
            # Create summary
            summary = {
                "pdf_path": self.pdf_path,
                "output_directory": self.output_dir,
                "total_pages": structure_info["total_pages"],
                "images_extracted": len(images_info),
                "tables_extracted": len(tables_info),
                "content_blocks": len(content_blocks),
                "full_text_length": len(full_text),
                "analysis_prompts": len(analysis_prompts),
                "directories": self.directories
            }
            
            # Save summary
            summary_file = os.path.join(self.output_dir, "processing_summary.json")
            save_json(summary, summary_file)
            
            logger.info(f"Processing complete! Output saved to: {self.output_dir}")
            return summary
            
        except Exception as e:
            logger.error(f"Error in complete processing: {e}")
            raise

    def _is_duplicate_or_contained_image(self, bbox, existing_images):
        """Check if an image is a duplicate or contained within another image."""
        for existing in existing_images:
            existing_bbox = existing["bbox"]
            
            # Check for exact duplicates (within tolerance)
            if (abs(existing_bbox[0] - bbox[0]) < 5 and 
                abs(existing_bbox[1] - bbox[1]) < 5 and
                abs(existing_bbox[2] - bbox[2]) < 5 and
                abs(existing_bbox[3] - bbox[3]) < 5):
                return True
            
            # Check if current bbox is contained within existing bbox
            if (existing_bbox[0] <= bbox[0] and existing_bbox[1] <= bbox[1] and
                existing_bbox[2] >= bbox[2] and existing_bbox[3] >= bbox[3]):
                # More strict containment check: ensure the contained image is significantly smaller
                existing_area = (existing_bbox[2] - existing_bbox[0]) * (existing_bbox[3] - existing_bbox[1])
                current_area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
                if current_area < existing_area * 0.5:  # Current is less than 50% of existing (more strict)
                    return True
            
            # Check if existing bbox is contained within current bbox (reverse containment)
            if (bbox[0] <= existing_bbox[0] and bbox[1] <= existing_bbox[1] and
                bbox[2] >= existing_bbox[2] and bbox[3] >= existing_bbox[3]):
                # If current image contains existing image and is much larger, mark as duplicate
                existing_area = (existing_bbox[2] - existing_bbox[0]) * (existing_bbox[3] - existing_bbox[1])
                current_area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
                if existing_area < current_area * 0.5:  # Existing is less than 50% of current
                    return True
        
        return False

    def _filter_contained_images(self, images):
        """Filter out images that are contained within larger images or significantly overlap."""
        filtered = []
        
        # Sort images by area (largest first)
        sorted_images = sorted(images, key=lambda img: 
            (img["bbox"][2] - img["bbox"][0]) * (img["bbox"][3] - img["bbox"][1]), 
            reverse=True)
        
        for current in sorted_images:
            current_bbox = current["bbox"]
            is_contained_or_overlapping = False
            
            # Check if current image is contained in or significantly overlaps with any already accepted image
            for accepted in filtered:
                accepted_bbox = accepted["bbox"]
                
                # Check if current is contained within accepted
                if (accepted_bbox[0] <= current_bbox[0] and accepted_bbox[1] <= current_bbox[1] and
                    accepted_bbox[2] >= current_bbox[2] and accepted_bbox[3] >= current_bbox[3]):
                    # More strict size difference check
                    accepted_area = (accepted_bbox[2] - accepted_bbox[0]) * (accepted_bbox[3] - accepted_bbox[1])
                    current_area = (current_bbox[2] - current_bbox[0]) * (current_bbox[3] - current_bbox[1])
                    if current_area < accepted_area * 0.5:  # Current is less than 50% of accepted (more strict)
                        is_contained_or_overlapping = True
                        break
                
                # Check for significant overlap (new logic)
                overlap_area = self._calculate_overlap_area(current_bbox, accepted_bbox)
                current_area = (current_bbox[2] - current_bbox[0]) * (current_bbox[3] - current_bbox[1])
                accepted_area = (accepted_bbox[2] - accepted_bbox[0]) * (accepted_bbox[3] - accepted_bbox[1])
                
                # If overlap is more than 70% of the smaller image, consider it a duplicate
                smaller_area = min(current_area, accepted_area)
                if overlap_area > smaller_area * 0.7:
                    is_contained_or_overlapping = True
                    break
            
            if not is_contained_or_overlapping:
                filtered.append(current)
        
        # Re-assign IDs to maintain sequential numbering
        for i, img in enumerate(filtered):
            page_num = img["id"].split("_")[1]
            img["id"] = f"page_{page_num}_img_{i+1}"
        
        return filtered

    def _calculate_overlap_area(self, bbox1, bbox2):
        """Calculate the overlapping area between two bounding boxes."""
        # Calculate intersection coordinates
        x1 = max(bbox1[0], bbox2[0])
        y1 = max(bbox1[1], bbox2[1])
        x2 = min(bbox1[2], bbox2[2])
        y2 = min(bbox1[3], bbox2[3])
        
        # If there's no overlap, return 0
        if x1 >= x2 or y1 >= y2:
            return 0
        
        # Calculate overlap area
        return (x2 - x1) * (y2 - y1)

    def _clean_text_formatting(self, text):
        """Clean and format text for better readability."""
        import re
        
        # Split into lines and clean each line
        lines = text.split('\n')
        cleaned_lines = []
        
        for line in lines:
            line = line.strip()
            if line:
                cleaned_lines.append(line)
        
        # Join lines and handle paragraph breaks
        text = '\n'.join(cleaned_lines)
        
        # Fix common text extraction issues
        # 1. Remove excessive spaces
        text = re.sub(r' +', ' ', text)
        
        # 2. Handle hyphenated words at line breaks
        text = re.sub(r'-\n([a-z])', r'\1', text)
        
        # 3. Join lines that should be part of the same sentence/paragraph
        lines = text.split('\n')
        formatted_lines = []
        i = 0
        
        while i < len(lines):
            current_line = lines[i].strip()
            
            # Skip empty lines
            if not current_line:
                i += 1
                continue
            
            # Check if this line should be joined with the next
            should_join = False
            if i < len(lines) - 1:
                next_line = lines[i + 1].strip()
                
                # Don't join if current line ends with sentence-ending punctuation
                if current_line.endswith(('.', '!', '?', ':', ';')):
                    should_join = False
                # Don't join if next line starts with list markers or is a new section
                elif (next_line.startswith(('[', '•', '-', '◦')) or 
                      re.match(r'^\d+\.', next_line) or  # numbered lists
                      next_line.startswith(('---', 'Page')) or  # page breaks
                      len(current_line) > 150):  # Don't join very long lines
                    should_join = False
                # Don't join if next line starts with uppercase (likely new sentence/section)
                elif next_line and next_line[0].isupper() and len(current_line) > 50:
                    should_join = False
                # Join if next line starts with lowercase or is a continuation
                elif (next_line and 
                      (not next_line[0].isupper() or 
                       current_line.endswith((',', 'and', 'or', 'but', 'with', 'in', 'on', 'at', 'to', 'for')) or
                       len(current_line) < 80)):  # Short lines are more likely to need joining
                    should_join = True
            
            if should_join and i < len(lines) - 1:
                next_line = lines[i + 1].strip()
                # Join with a space
                current_line += ' ' + next_line
                i += 2  # Skip the next line since we've joined it
            else:
                i += 1
            
            formatted_lines.append(current_line)
        
        # Join with double newlines for paragraph separation, but be smarter about it
        result_paragraphs = []
        for line in formatted_lines:
            # Check if this line should start a new paragraph
            if (line.startswith(('[', '•', '-', '◦')) or 
                re.match(r'^\d+\.', line) or  # numbered lists
                line.startswith(('---', 'Page')) or  # page breaks
                len(line) > 200):  # Very long lines get their own paragraph
                result_paragraphs.append(line)
            else:
                # Try to group related short lines together
                if (result_paragraphs and 
                    len(result_paragraphs[-1]) < 150 and 
                    len(line) < 150 and
                    not result_paragraphs[-1].endswith(('.', '!', '?', ':'))):
                    # Append to previous paragraph
                    result_paragraphs[-1] += ' ' + line
                else:
                    result_paragraphs.append(line)
        
        return '\n\n'.join(result_paragraphs)

    def _is_likely_diagram(self, bbox, page_width, page_height, area, page_area):
        """
        Determine if a drawing is likely to be a real diagram/graphic rather than text formatting.
        
        Args:
            bbox: Bounding box of the drawing [x0, y0, x1, y1]
            page_width: Width of the page
            page_height: Height of the page
            area: Area of the drawing
            page_area: Total area of the page
            
        Returns:
            bool: True if likely a diagram, False otherwise
        """
        width = bbox[2] - bbox[0]
        height = bbox[3] - bbox[1]
        
        # Basic size requirements - must be substantial enough to be a diagram
        if width < 80 or height < 80:
            return False
            
        # Must not cover too much of the page (likely page layout elements)
        area_ratio = area / page_area
        if area_ratio > 0.7:  # More than 70% of page
            return False
            
        # Must not be too thin (likely borders or lines)
        aspect_ratio = width / height
        if aspect_ratio > 10 or aspect_ratio < 0.1:  # Too thin in either direction
            return False
            
        # Must not be positioned like typical text blocks
        # Text blocks are usually full-width or positioned at margins
        margin_threshold = page_width * 0.1  # 10% margin
        
        # If it spans most of the page width, it's likely text or layout
        if width > page_width * 0.85:
            return False
            
        # If it's positioned exactly at page margins, it's likely text
        if (abs(bbox[0]) < margin_threshold or  # Left margin
            abs(bbox[2] - page_width) < margin_threshold):  # Right margin
            # But allow if it's clearly not full-width
            if width > page_width * 0.6:
                return False
                
        # Additional checks for diagram-like characteristics
        # Diagrams are often more square-ish and positioned in content areas
        
        # Prefer more square-ish shapes (typical for diagrams, charts)
        if 0.3 <= aspect_ratio <= 3.0:
            # Good aspect ratio for diagrams
            
            # Check if it's positioned in a content area (not at very top/bottom)
            vertical_margin = page_height * 0.1
            if (bbox[1] > vertical_margin and  # Not at very top
                bbox[3] < page_height - vertical_margin):  # Not at very bottom
                return True
                
            # Even if at top/bottom, allow if it's clearly diagram-sized
            if area > page_area * 0.05:  # At least 5% of page
                return True
                
        return False
    
    def _detect_images_by_captions(self, fitz_page, page_num):
        """
        Detect images based on figure captions by intelligently finding actual image boundaries.
        
        Args:
            fitz_page: PyMuPDF page object
            page_num: Page number (1-indexed)
            
        Returns:
            List of detected image dictionaries
        """
        detected_images = []
        
        # Get all text blocks on the page
        text_blocks = fitz_page.get_text("dict")["blocks"]
        
        # Look for figure captions (text containing "Figure")
        for block in text_blocks:
            if "lines" in block:
                for line in block["lines"]:
                    for span in line["spans"]:
                        text = span.get("text", "").strip()
                        # More flexible caption detection
                        if (text.lower().startswith("figure") and 
                            ("." in text or len(text.split()) >= 2)):  # Allow "Figure X" without period
                            # Found a figure caption
                            caption_bbox = block["bbox"]
                            
                            # Smart image boundary detection
                            actual_image_bbox = self._find_actual_image_near_caption(
                                fitz_page, caption_bbox, text_blocks
                            )
                            
                            if actual_image_bbox:
                                detected_images.append({
                                    "id": f"page_{page_num}_img_{len(detected_images)+1}",
                                    "bbox": actual_image_bbox,
                                    "xref": None,
                                    "method": "caption_based",
                                    "caption_text": text
                                })
                                logger.debug(f"Caption-based detection found: {text} at {actual_image_bbox}")
                            else:
                                logger.debug(f"Caption found but no image area detected: {text}")
                        elif "figure" in text.lower() and len(text.split()) <= 5:
                            # Log potential captions that might be missed
                            logger.debug(f"Potential figure caption (not detected): {text}")
        
        return detected_images
    
    def _find_actual_image_near_caption(self, fitz_page, caption_bbox, all_text_blocks):
        """
        Find the actual image boundaries near a caption by analyzing content density.
        
        Args:
            fitz_page: PyMuPDF page object
            caption_bbox: Bounding box of the caption
            all_text_blocks: All text blocks on the page
            
        Returns:
            Tuple representing actual image bbox or None if not found
        """
        page_width = fitz_page.rect.width
        page_height = fitz_page.rect.height
        
        # Check if caption is near bottom of page (might need to search below)
        caption_y_center = (caption_bbox[1] + caption_bbox[3]) / 2
        is_near_bottom = caption_y_center > (page_height * 0.8)  # Bottom 20% of page
        
        if is_near_bottom:
            # For captions near bottom, search both above AND below
            search_x0 = max(0, caption_bbox[0] - 100)
            search_y0 = max(0, caption_bbox[1] - 200)  # Smaller search above
            search_x1 = min(page_width, caption_bbox[2] + 100)
            search_y1 = min(page_height, caption_bbox[3] + 100)  # Also search below
            
            logger.debug(f"Caption near bottom detected, searching above and below: {caption_bbox}")
        else:
            # Standard search area above the caption
            search_x0 = max(0, caption_bbox[0] - 100)
            search_y0 = max(0, caption_bbox[1] - 400)  # Look up to 400 points above
            search_x1 = min(page_width, caption_bbox[2] + 100)
            search_y1 = caption_bbox[1] - 10  # Leave small gap above caption
        
        # Method 1: Look for existing drawings/graphics in the search area
        drawings = fitz_page.get_drawings()
        for drawing in drawings:
            if drawing.get("rect"):
                draw_bbox = drawing["rect"]
                # Check if drawing overlaps with search area
                if self._bbox_overlaps(draw_bbox, (search_x0, search_y0, search_x1, search_y1)):
                    # Expand to include the full drawing
                    expanded_bbox = self._expand_bbox_to_content(fitz_page, draw_bbox, all_text_blocks)
                    logger.debug(f"Found drawing for caption, bbox: {expanded_bbox}")
                    return expanded_bbox
        
        # Method 2: Look for embedded images in the search area
        image_list = fitz_page.get_images(full=True)
        for img in image_list:
            try:
                img_bbox = fitz_page.get_image_bbox(img[0])
                if self._bbox_overlaps(img_bbox, (search_x0, search_y0, search_x1, search_y1)):
                    logger.debug(f"Found embedded image for caption, bbox: {img_bbox}")
                    return tuple(img_bbox)
            except:
                continue
        
        # Method 3: Find content-sparse area (likely contains image)
        sparse_area = self._find_content_sparse_area(
            fitz_page, (search_x0, search_y0, search_x1, search_y1), all_text_blocks
        )
        if sparse_area:
            logger.debug(f"Found sparse area for caption, bbox: {sparse_area}")
        else:
            logger.debug(f"No image area found for caption at {caption_bbox}")
        
        return sparse_area
    
    def _bbox_overlaps(self, bbox1, bbox2):
        """Check if two bounding boxes overlap."""
        return not (bbox1[2] < bbox2[0] or bbox1[0] > bbox2[2] or 
                   bbox1[3] < bbox2[1] or bbox1[1] > bbox2[3])
    
    def _expand_bbox_to_content(self, fitz_page, initial_bbox, all_text_blocks):
        """Expand bounding box to include related visual content."""
        x0, y0, x1, y1 = initial_bbox
        
        # Expand slightly to capture related elements
        margin = 20
        x0 = max(0, x0 - margin)
        y0 = max(0, y0 - margin)
        x1 = min(fitz_page.rect.width, x1 + margin)
        y1 = min(fitz_page.rect.height, y1 + margin)
        
        return (x0, y0, x1, y1)
    
    def _find_content_sparse_area(self, fitz_page, search_area, all_text_blocks):
        """
        Find area with minimal text content (likely contains image).
        
        Args:
            fitz_page: PyMuPDF page object
            search_area: Area to search within (x0, y0, x1, y1)
            all_text_blocks: All text blocks on the page
            
        Returns:
            Tuple representing the sparse content area or None
        """
        search_x0, search_y0, search_x1, search_y1 = search_area
        
        # Find text blocks that intersect with search area
        intersecting_text = []
        for block in all_text_blocks:
            if "lines" in block:  # Text block
                block_bbox = block["bbox"]
                if self._bbox_overlaps(block_bbox, search_area):
                    intersecting_text.append(block_bbox)
        
        if not intersecting_text:
            # No text in search area - likely all image
            width = search_x1 - search_x0
            height = search_y1 - search_y0
            if width > 100 and height > 50:  # Reasonable size
                return search_area
            return None
        
        # Find the largest gap between text blocks (likely image area)
        # Sort text blocks by vertical position
        intersecting_text.sort(key=lambda bbox: bbox[1])
        
        largest_gap = None
        max_gap_height = 0
        
        for i in range(len(intersecting_text) - 1):
            current_bottom = intersecting_text[i][3]
            next_top = intersecting_text[i + 1][1]
            gap_height = next_top - current_bottom
            
            if gap_height > max_gap_height and gap_height > 50:  # Minimum gap
                max_gap_height = gap_height
                # Create bbox for the gap area
                gap_x0 = max(search_x0, min(intersecting_text[i][0], intersecting_text[i + 1][0]) - 20)
                gap_x1 = min(search_x1, max(intersecting_text[i][2], intersecting_text[i + 1][2]) + 20)
                largest_gap = (gap_x0, current_bottom, gap_x1, next_top)
        
        # Also check area above first text block
        if intersecting_text:
            first_text_top = intersecting_text[0][1]
            if first_text_top - search_y0 > 50:  # Significant space above
                gap_height = first_text_top - search_y0
                if gap_height > max_gap_height:
                    gap_x0 = max(search_x0, intersecting_text[0][0] - 20)
                    gap_x1 = min(search_x1, intersecting_text[0][2] + 20)
                    largest_gap = (gap_x0, search_y0, gap_x1, first_text_top)
        
        return largest_gap

    def _is_meaningful_image(self, pix, bbox):
        """
        Check if the extracted image is meaningful (not just empty space or tiny artifacts).
        
        Args:
            pix: PyMuPDF pixmap object
            bbox: Bounding box [x0, y0, x1, y1]
            
        Returns:
            bool: True if image appears meaningful, False otherwise
        """
        try:
            # Size validation - must be reasonably sized
            width = bbox[2] - bbox[0]
            height = bbox[3] - bbox[1]
            
            # Minimum meaningful size thresholds
            if width < 50 or height < 50:
                return False
            
            # Check if image has sufficient content diversity
            # Convert pixmap to bytes and analyze
            img_data = pix.tobytes("png")
            
            # Very small file size indicates likely empty/minimal content
            if len(img_data) < 1000:  # Less than 1KB is suspicious
                return False
            
            # Additional checks could be added here:
            # - Color diversity analysis
            # - Edge detection
            # - Content density analysis
            
            return True
            
        except Exception as e:
            logger.warning(f"Error validating image meaningfulness: {e}")
            return True  # Default to including if validation fails

class ImageAnalysisHelper:
    """
    Helper class for image analysis workflows.
    Provides utilities for working with extracted images and their context.
    """
    
    def __init__(self, extraction_directory: str):
        """
        Initialize with extraction directory.
        
        Args:
            extraction_directory: Directory containing extracted PDF content
        """
        self.extraction_dir = extraction_directory
        self.images_metadata = self._load_images_metadata()
        self.content_blocks = self._load_content_blocks()
    
    def _load_images_metadata(self) -> List[ImageInfo]:
        """Load images metadata from JSON file."""
        metadata_file = os.path.join(self.extraction_dir, "images_metadata.json")
        data = load_json(metadata_file)
        
        if data:
            return [ImageInfo(**item) for item in data]
        return []
    
    def _load_content_blocks(self) -> List[ContentBlock]:
        """Load content blocks from JSON file."""
        blocks_file = os.path.join(self.extraction_dir, "sequential_analysis.json")
        data = load_json(blocks_file)
        
        if data:
            return [ContentBlock(**item) for item in data]
        return []
    
    def get_images_for_analysis(self) -> List[Dict[str, Any]]:
        """
        Get all images ready for analysis with their metadata.
        
        Returns:
            List of image dictionaries with analysis information
        """
        images_for_analysis = []
        
        for image_info in self.images_metadata:
            if os.path.exists(image_info.file_path):
                images_for_analysis.append({
                    "image_id": image_info.image_id,
                    "page_num": image_info.page_num,
                    "file_path": image_info.file_path,
                    "context_before": image_info.context_before,
                    "context_after": image_info.context_after,
                    "nearby_tables": image_info.nearby_tables,
                    "bbox": image_info.bbox
                })
        
        return images_for_analysis
    
    def create_analysis_prompt(self, image_data: Dict[str, Any]) -> str:
        """
        Create analysis prompt for a specific image.
        
        Args:
            image_data: Image data dictionary
            
        Returns:
            Formatted analysis prompt
        """
        # Find corresponding ImageInfo
        for img in self.images_metadata:
            if img.image_id == image_data["image_id"]:
                return create_analysis_prompt(img, self.content_blocks)
        
        return f"Analysis prompt for {image_data['image_id']} could not be generated."

def main():
    """Command line interface for PDF processing."""
    import sys
    
    if len(sys.argv) != 2:
        print("Usage: python pdf_analyzer.py <pdf_file>")
        sys.exit(1)
    
    pdf_file = sys.argv[1]
    
    try:
        analyzer = PDFAnalyzer(pdf_file)
        result = analyzer.process_complete()
        
        print("\nProcessing Results:")
        print(f"Output Directory: {result['output_directory']}")
        print(f"Images Extracted: {result['images_extracted']}")
        print(f"Tables Extracted: {result['tables_extracted']}")
        print(f"Content Blocks: {result['content_blocks']}")
        
    except Exception as e:
        print(f"Error processing PDF: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()