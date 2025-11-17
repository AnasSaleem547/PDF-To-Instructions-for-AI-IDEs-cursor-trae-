"""
Interactive PDF Analyzer - Streamlit Web Application
Provides a user-friendly interface for PDF processing and analysis.
"""

import streamlit as st
import os
import json
from pathlib import Path
import pandas as pd
from PIL import Image
import tempfile
import shutil
from typing import Dict, List, Any

from pdf_analyzer import PDFAnalyzer, ImageAnalysisHelper
from utils import format_file_size, load_json

# Page configuration
st.set_page_config(
    page_title="PDF Analyzer",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for better styling and optimized layout
st.markdown("""
<style>
    .main-header {
        font-size: 2.2rem;
        color: #1f77b4;
        text-align: center;
        margin-bottom: 1rem;
        margin-top: 0.5rem;
    }
    .section-header {
        font-size: 1.3rem;
        color: #2e8b57;
        border-bottom: 2px solid #2e8b57;
        padding-bottom: 0.3rem;
        margin: 1rem 0 0.8rem 0;
    }
    .info-box {
        background-color: #f0f8ff;
        padding: 0.8rem;
        border-radius: 0.5rem;
        border-left: 4px solid #1f77b4;
        margin: 0.8rem 0;
        font-size: 0.95rem;
    }
    .success-box {
        background-color: #f0fff0;
        padding: 0.8rem;
        border-radius: 0.5rem;
        border-left: 4px solid #32cd32;
        margin: 0.8rem 0;
    }

    /* Reduce default Streamlit spacing */
    .block-container {
        padding-top: 1rem;
        padding-bottom: 1rem;
    }
    /* Compact file uploader */
    .stFileUploader > div {
        padding-top: 0.5rem;
    }
    /* Reduce header spacing */
    h1, h2, h3 {
        margin-top: 0.5rem !important;
        margin-bottom: 0.5rem !important;
    }
</style>
""", unsafe_allow_html=True)

def initialize_session_state():
    """Initialize session state variables."""
    if 'processed_data' not in st.session_state:
        st.session_state.processed_data = None
    if 'current_pdf' not in st.session_state:
        st.session_state.current_pdf = None
    if 'extraction_dir' not in st.session_state:
        st.session_state.extraction_dir = None
    if 'uploaded_file_name' not in st.session_state:
        st.session_state.uploaded_file_name = None

def display_header():
    """Display the main application header."""
    st.markdown('<h1 class="main-header">📄 PDF Analyzer</h1>', unsafe_allow_html=True)

def file_upload_section():
    """Handle file upload and processing."""
    st.markdown('<h2 class="section-header">📤 Upload PDF Document</h2>', unsafe_allow_html=True)
    
    # Use a unique key for the file uploader to ensure proper state management
    uploaded_file = st.file_uploader(
        "Choose a PDF file",
        type=['pdf'],
        help="Upload a PDF document for analysis. Maximum file size: 200MB",
        key="pdf_uploader"
    )
    
    # Handle file upload state changes
    if uploaded_file is not None:
        current_file_name = uploaded_file.name
        
        # Check if this is a new file
        if st.session_state.uploaded_file_name != current_file_name:
            # New file uploaded - clear previous data
            st.session_state.uploaded_file_name = current_file_name
            st.session_state.processed_data = None
            st.session_state.current_pdf = None
            st.session_state.extraction_dir = None
        
        # File uploaded - no display needed, just handle state
        
        # Process button - only show if file hasn't been processed yet
        if st.session_state.current_pdf != current_file_name:
            if st.button("🚀 Process PDF", type="primary", key="process_button"):
                process_pdf(uploaded_file)
        else:
            st.success("✅ File already processed! View results below or upload a new file.")
    else:
        # No file uploaded - clear the file name state
        if st.session_state.uploaded_file_name is not None:
            st.session_state.uploaded_file_name = None
    
    return uploaded_file

def process_pdf(uploaded_file):
    """Process the uploaded PDF file."""
    try:
        # Create temporary file
        with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp_file:
            tmp_file.write(uploaded_file.getvalue())
            tmp_path = tmp_file.name
        
        # Create output directory with proper naming convention
        pdf_name = Path(uploaded_file.name).stem
        output_dir = f"{pdf_name}_extracted"
        
        # Show processing status
        with st.spinner('Processing PDF... This may take a few moments.'):
            progress_bar = st.progress(0)
            status_text = st.empty()
            
            # Initialize analyzer with custom output directory
            status_text.text("Initializing PDF analyzer...")
            progress_bar.progress(10)
            
            analyzer = PDFAnalyzer(tmp_path, output_dir)
            
            # Scan structure
            status_text.text("Scanning document structure...")
            progress_bar.progress(30)
            analyzer.scan_structure()
            
            # Extract images
            status_text.text("Extracting images with context...")
            progress_bar.progress(50)
            analyzer.extract_images()
            
            # Extract tables
            status_text.text("Extracting tables...")
            progress_bar.progress(70)
            analyzer.extract_tables()
            
            # Extract full text
            status_text.text("Extracting full text content...")
            progress_bar.progress(75)
            analyzer.extract_full_text()
            
            # Create analysis
            status_text.text("Creating sequential analysis...")
            progress_bar.progress(85)
            analyzer.create_sequential_analysis()
            analyzer.get_image_analysis_prompts()
            
            # Complete processing
            status_text.text("Finalizing results...")
            progress_bar.progress(100)
            
            result = analyzer.process_complete()
        
        # Clean up temporary file safely
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except PermissionError:
            # File might still be in use, try to close it gracefully
            import gc
            gc.collect()
            try:
                os.unlink(tmp_path)
            except PermissionError:
                # If still can't delete, log but don't fail
                st.warning("⚠️ Temporary file cleanup delayed - will be cleaned up automatically")
        
        # Store results in session state
        st.session_state.processed_data = result
        st.session_state.current_pdf = uploaded_file.name
        st.session_state.extraction_dir = result['output_directory']
        
        # Show success message
        st.markdown(f"""
        <div class="success-box">
            <strong>✅ Processing Complete!</strong><br>
            Successfully processed <strong>{uploaded_file.name}</strong><br>
            📊 <strong>{result['images_extracted']}</strong> images extracted<br>
            📋 <strong>{result['tables_extracted']}</strong> tables extracted<br>
            📄 <strong>{result['content_blocks']}</strong> content blocks identified
        </div>
        """, unsafe_allow_html=True)
        
        st.rerun()
        
    except Exception as e:
        st.error(f"❌ Error processing PDF: {str(e)}")
        # Clean up on error safely
        if 'tmp_path' in locals() and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except PermissionError:
                # File might still be in use, ignore cleanup error
                pass

def display_processing_results():
    """Display the results of PDF processing."""
    if st.session_state.processed_data is None:
        return
    
    data = st.session_state.processed_data
    
    st.markdown('<h2 class="section-header">📊 Processing Results</h2>', unsafe_allow_html=True)
    
    # Summary metrics
    col1, col2, col3, col4 = st.columns(4)
    
    with col1:
        st.metric("📄 Pages", data['total_pages'])
    with col2:
        st.metric("🖼️ Images", data['images_extracted'])
    with col3:
        st.metric("📊 Tables", data['tables_extracted'])
    with col4:
        st.metric("📋 Content Blocks", data['content_blocks'])
    
    # Tabs for different content types
    tab1, tab2, tab3, tab4, tab5 = st.tabs(["🖼️ Images", "📊 Tables", "📄 Full Text", "📋 Content Flow", "🤖 AI Analysis"])
    
    with tab1:
        display_images_section()
    
    with tab2:
        display_tables_section()
    
    with tab3:
        display_full_text_section()
    
    with tab4:
        display_content_flow_section()
    
    with tab5:
        display_ai_analysis_section()

def display_images_section():
    """Display extracted images with context."""
    if not st.session_state.extraction_dir:
        return
    
    try:
        helper = ImageAnalysisHelper(st.session_state.extraction_dir)
        images = helper.get_images_for_analysis()
        
        if not images:
            st.info("No images found in the document.")
            return
        
        st.markdown(f"**Found {len(images)} images in the document:**")
        
        for i, image_data in enumerate(images):
            with st.expander(f"🖼️ {image_data['image_id']} (Page {image_data['page_num']})", expanded=i==0):
                col1, col2 = st.columns([1, 2])
                
                with col1:
                    if os.path.exists(image_data['file_path']):
                        try:
                            img = Image.open(image_data['file_path'])
                            st.image(img, caption=image_data['image_id'], use_container_width=True)
                        except Exception as e:
                            st.error(f"Could not display image: {e}")
                    else:
                        st.error("Image file not found")
                
                with col2:
                    st.markdown("**📍 Context Information:**")
                    
                    if image_data['context_before']:
                        st.markdown(f"**Text Before:** {image_data['context_before'][:200]}...")
                    
                    if image_data['context_after']:
                        st.markdown(f"**Text After:** {image_data['context_after'][:200]}...")
                    
                    if image_data['nearby_tables']:
                        st.markdown(f"**Nearby Tables:** {', '.join(image_data['nearby_tables'])}")
                    
                    st.markdown(f"**Position:** {image_data['bbox']}")
                    
                    # Analysis prompt button
                    if st.button(f"🤖 Generate Analysis Prompt", key=f"prompt_{image_data['image_id']}"):
                        prompt = helper.create_analysis_prompt(image_data)
                        st.text_area("Analysis Prompt:", prompt, height=300, key=f"prompt_text_{image_data['image_id']}")
    
    except Exception as e:
        st.error(f"Error displaying images: {e}")

def display_tables_section():
    """Display extracted tables."""
    if not st.session_state.extraction_dir:
        return
    
    try:
        tables_dir = os.path.join(st.session_state.extraction_dir, 'tables')
        
        if not os.path.exists(tables_dir):
            st.info("No tables found in the document.")
            return
        
        csv_files = [f for f in os.listdir(tables_dir) if f.endswith('.csv')]
        
        if not csv_files:
            st.info("No table data available.")
            return
        
        st.markdown(f"**Found {len(csv_files)} tables in the document:**")
        
        for csv_file in sorted(csv_files):
            table_name = csv_file.replace('.csv', '')
            
            with st.expander(f"📊 {table_name}", expanded=False):
                try:
                    csv_path = os.path.join(tables_dir, csv_file)
                    df = pd.read_csv(csv_path)
                    
                    st.markdown(f"**Rows:** {len(df)} | **Columns:** {len(df.columns)}")
                    st.dataframe(df, use_container_width=True)
                    
                    # Download button
                    with open(csv_path, 'rb') as f:
                        st.download_button(
                            label=f"📥 Download {csv_file}",
                            data=f.read(),
                            file_name=csv_file,
                            mime='text/csv'
                        )
                
                except Exception as e:
                    st.error(f"Error loading table {csv_file}: {e}")
    
    except Exception as e:
        st.error(f"Error displaying tables: {e}")

def display_full_text_section():
    """Display the full text content with image references."""
    if st.session_state.extraction_dir is None:
        return
    
    st.markdown('<h3 class="section-header">📄 Full Text Content</h3>', unsafe_allow_html=True)
    
    try:
        # Load full text file
        text_file = os.path.join(st.session_state.extraction_dir, 'text', 'full_text.txt')
        
        if os.path.exists(text_file):
            with open(text_file, 'r', encoding='utf-8') as f:
                full_text = f.read()
            
            if full_text.strip():
                st.markdown("**Complete document text with image and table references in reading order:**")
                
                # Display text in a scrollable container
                st.text_area(
                    "Full Text Content",
                    value=full_text,
                    height=400,
                    help="This shows the complete text content with [IMAGE] and [TABLE] placeholders where visual elements appear in the document."
                )
                
                # Download button
                st.download_button(
                    label="📥 Download Full Text",
                    data=full_text,
                    file_name=f"{Path(st.session_state.current_pdf).stem}_full_text.txt",
                    mime="text/plain"
                )
                
                # Statistics
                col1, col2, col3 = st.columns(3)
                with col1:
                    st.metric("📝 Total Characters", len(full_text))
                with col2:
                    st.metric("📄 Word Count", len(full_text.split()))
                with col3:
                    image_refs = full_text.count('[IMAGE:')
                    table_refs = full_text.count('[TABLE:')
                    st.metric("🔗 References", f"{image_refs + table_refs}")
            else:
                st.info("No text content was extracted from this document.")
        else:
            st.warning("Full text file not found. Please reprocess the document.")
            
    except Exception as e:
        st.error(f"Error loading full text: {str(e)}")

def display_content_flow_section():
    """Display sequential content flow."""
    if not st.session_state.extraction_dir:
        return
    
    try:
        analysis_file = os.path.join(st.session_state.extraction_dir, 'sequential_analysis.json')
        
        if not os.path.exists(analysis_file):
            st.info("Sequential analysis not available.")
            return
        
        content_blocks = load_json(analysis_file)
        
        if not content_blocks:
            st.info("No content blocks found.")
            return
        
        st.markdown(f"**Document flow with {len(content_blocks)} content blocks:**")
        
        # Group by page
        pages = {}
        for block in content_blocks:
            page_num = block['page_num']
            if page_num not in pages:
                pages[page_num] = []
            pages[page_num].append(block)
        
        for page_num in sorted(pages.keys()):
            with st.expander(f"📄 Page {page_num} ({len(pages[page_num])} blocks)", expanded=page_num==1):
                for block in pages[page_num]:
                    icon = {"text": "📝", "image": "🖼️", "table": "📊"}.get(block['type'], "📄")
                    
                    st.markdown(f"""
                    **{icon} {block['type'].title()}:** {str(block['content'])[:100]}{'...' if len(str(block['content'])) > 100 else ''}
                    """)
    
    except Exception as e:
        st.error(f"Error displaying content flow: {e}")

def display_ai_analysis_section():
    """Display AI analysis tools and prompts."""
    if not st.session_state.extraction_dir:
        return
    
    st.markdown("### 🤖 AI Analysis Tools")
    
    st.markdown("""
    <div class="info-box">
        <strong>AI Analysis Workflow:</strong><br>
        1. Select an image from the extracted content<br>
        2. Generate a contextual analysis prompt<br>
        3. Use the prompt with any AI assistant (ChatGPT, Claude, etc.)<br>
        4. Get detailed insights about the image in context
    </div>
    """, unsafe_allow_html=True)
    
    try:
        helper = ImageAnalysisHelper(st.session_state.extraction_dir)
        images = helper.get_images_for_analysis()
        
        if images:
            # Image selector
            image_options = [f"{img['image_id']} (Page {img['page_num']})" for img in images]
            selected_image = st.selectbox("Select an image for analysis:", image_options)
            
            if selected_image:
                # Find selected image data
                selected_idx = image_options.index(selected_image)
                image_data = images[selected_idx]
                
                col1, col2 = st.columns([1, 2])
                
                with col1:
                    if os.path.exists(image_data['file_path']):
                        img = Image.open(image_data['file_path'])
                        st.image(img, caption=image_data['image_id'], use_container_width=True)
                
                with col2:
                    st.markdown("**🎯 Analysis Prompt:**")
                    prompt = helper.create_analysis_prompt(image_data)
                    st.text_area("Copy this prompt to use with any AI assistant:", prompt, height=400)
                    
                    # Copy button (using JavaScript)
                    st.markdown("""
                    <script>
                    function copyToClipboard() {
                        const textArea = document.querySelector('textarea');
                        textArea.select();
                        document.execCommand('copy');
                        alert('Prompt copied to clipboard!');
                    }
                    </script>
                    """, unsafe_allow_html=True)
        
        # Analysis prompts file
        prompts_file = os.path.join(st.session_state.extraction_dir, 'analysis', 'image_analysis_prompts.json')
        if os.path.exists(prompts_file):
            st.markdown("### 📋 All Analysis Prompts")
            
            if st.button("📥 Download All Analysis Prompts"):
                with open(prompts_file, 'r', encoding='utf-8') as f:
                    prompts_data = f.read()
                
                st.download_button(
                    label="📥 Download Prompts JSON",
                    data=prompts_data,
                    file_name="image_analysis_prompts.json",
                    mime="application/json"
                )
    
    except Exception as e:
        st.error(f"Error in AI analysis section: {e}")

def sidebar_info():
    """Display sidebar information and controls."""
    with st.sidebar:
        st.markdown("### 📄 PDF Analyzer")
        
        st.markdown("---")
        
        st.markdown("""
        ### 🚀 Features
        - **PDF Structure Scanning**: Identify all content elements
        - **Image Extraction**: Extract images with context
        - **Table Processing**: Convert tables to CSV format
        - **Sequential Analysis**: Understand document flow
        - **AI Integration**: Generate analysis prompts
        
        ### 📚 How to Use
        1. Upload a PDF document
        2. Wait for processing to complete
        3. Explore extracted content in tabs
        4. Use AI analysis for deeper insights
        
        ### 💡 Tips
        - Larger PDFs may take longer to process
        - Images are extracted with surrounding context
        - Tables are automatically converted to CSV
        - Analysis prompts work with any AI assistant
        """)

def main():
    """Main application function."""
    initialize_session_state()
    
    # Sidebar
    sidebar_info()
    
    # Main content
    display_header()
    
    # File upload section
    uploaded_file = file_upload_section()
    
    # Results section (only if data is processed)
    if st.session_state.processed_data:
        display_processing_results()
    
    # Footer
    st.markdown("---")
    st.markdown("""
    <div style="text-align: center; color: #666; margin-top: 2rem;">
        <p>📄 PDF Analyzer - Extract, Analyze, Understand</p>
        <p>Built with Streamlit • Powered by PyMuPDF & pdfplumber</p>
    </div>
    """, unsafe_allow_html=True)

if __name__ == "__main__":
    main()