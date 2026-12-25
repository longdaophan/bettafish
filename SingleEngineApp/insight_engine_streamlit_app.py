"""
Streamlit web interface
A dedicated interface for the Insight Agent.
"""

import os
import sys
import streamlit as st
from datetime import datetime
import json
import locale

# Set the UTF-8 encoding environment.
os.environ['PYTHONIOENCODING'] = 'utf-8'
os.environ['PYTHONUTF8'] = '1'

# Set the system encoding.
try:
    locale.setlocale(locale.LC_ALL, 'en_US.UTF-8')
except locale.Error:
    try:
        locale.setlocale(locale.LC_ALL, 'C.UTF-8')
    except locale.Error:
        pass

# Add the source directory to the Python path.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from SingleEngineApp.auto_search import should_start_auto_search

from InsightEngine import DeepSearchAgent, Config
from config import (
    INSIGHT_ENGINE_API_KEY,
    INSIGHT_ENGINE_BASE_URL,
    INSIGHT_ENGINE_MODEL_NAME,
    DB_HOST,
    DB_USER,
    DB_PASSWORD,
    DB_NAME,
    DB_PORT,
    DB_CHARSET,
)


def main():
    """Run the application entry point."""
    st.set_page_config(
        page_title="Insight Agent",
        page_icon="",
        layout="wide"
    )

    st.title("Insight Agent")
    st.markdown("AI agent for deep analysis of the private public-opinion database")
    st.markdown("Analyzes historical discussions and trends collected from supported social platforms and technology communities.")

    # Read URL parameters.
    try:
        # Use the current query_params API when available.
        query_params = st.query_params
        auto_query = query_params.get('query', '')
        auto_search = query_params.get('auto_search', 'false').lower() == 'true'
        request_id = query_params.get('request_id', '')
    except AttributeError:
        # Fall back for older Streamlit versions.
        query_params = st.experimental_get_query_params()
        auto_query = query_params.get('query', [''])[0]
        auto_search = query_params.get('auto_search', ['false'])[0].lower() == 'true'
        request_id = query_params.get('request_id', [''])[0]

    # ----- Runtime configuration -----

    model_name = INSIGHT_ENGINE_MODEL_NAME or "glm-4.5-flash"
    # Default research settings.
    max_reflections = 2
    max_content_length = 20000

    # Display the incoming research query.
    
    # Use the supplied query or show a placeholder.
    display_query = auto_query if auto_query else "Waiting for a research query from the main application..."
    
    # Read-only query display.
    st.text_area(
        "Current query",
        value=display_query,
        height=100,
        disabled=True,
        help="The query is controlled by the main application's search box.",
        label_visibility="hidden"
    )

    # Execute once per unique request_id. Streamlit sessions persist
    # across query-parameter changes, so a permanent boolean guard is unsafe.
    query = auto_query
    start_research = should_start_auto_search(
        st.session_state, query, auto_search, request_id
    )
    
    if auto_query and not auto_search:
        st.warning("Waiting for the search-start signal...")

    # Validate configuration.
    if start_research:
        if not query.strip():
            st.error("Enter a research query.")
            return


        if not INSIGHT_ENGINE_API_KEY:
            st.error("Set INSIGHT_ENGINE_API_KEY or LITELLM_API_KEY in the repository .env file.")
            return


        db_host = DB_HOST
        db_user = DB_USER
        db_password = DB_PASSWORD
        db_name = DB_NAME
        db_port = DB_PORT
        db_charset = DB_CHARSET

        # Build the agent configuration.
        config = Config(
            llm_api_key=INSIGHT_ENGINE_API_KEY,
            llm_base_url=INSIGHT_ENGINE_BASE_URL,
            llm_model_name=model_name,
            db_host=db_host,
            db_user=db_user,
            db_password=db_password,
            db_name=db_name,
            db_port=db_port,
            db_charset=db_charset,
            max_reflections=max_reflections,
            max_content_length=max_content_length,
            output_dir="insight_engine_streamlit_reports"
        )

        # Execute the research workflow.
        execute_research(query, config)


def execute_research(query: str, config: Config):
    """Execute the research workflow."""
    try:
        # Create progress indicators.
        progress_bar = st.progress(0)
        status_text = st.empty()

        # Initialize the agent.
        status_text.text("Initializing agent...")
        agent = DeepSearchAgent(config)
        st.session_state.agent = agent

        progress_bar.progress(10)

        # Generate the report outline.
        status_text.text("Generating report outline...")
        agent._generate_report_structure(query)
        progress_bar.progress(20)

        # Process report sections.
        total_paragraphs = len(agent.state.paragraphs)
        for i in range(total_paragraphs):
            status_text.text(f"Researching section {i + 1}/{total_paragraphs}: {agent.state.paragraphs[i].title}")

            # Run the initial search and summary.
            agent._initial_search_and_summary(i)
            progress_value = 20 + (i + 0.5) / total_paragraphs * 60
            progress_bar.progress(int(progress_value))

            # Run the reflection loop.
            agent._reflection_loop(i)
            agent.state.paragraphs[i].research.mark_completed()

            progress_value = 20 + (i + 1) / total_paragraphs * 60
            progress_bar.progress(int(progress_value))

        # Generate the final report.
        status_text.text("Generating final report...")
        final_report = agent._generate_final_report()
        progress_bar.progress(90)

        # Save the report.
        status_text.text("Saving report...")
        agent._save_report(final_report)
        progress_bar.progress(100)

        status_text.text("Research completed!")

        # Display results.
        display_results(agent, final_report)

    except Exception as e:
        st.error(f"Research failed: {str(e)}")


def display_results(agent: DeepSearchAgent, final_report: str):
    """Render the research results."""
    st.header("Work completed")

    # Results tabs (download option removed).
    tab1, tab2 = st.tabs(["Research summary", "Sources"])

    with tab1:
        st.markdown(final_report)

    with tab2:
        # Section details
        st.subheader("Section details")
        for i, paragraph in enumerate(agent.state.paragraphs):
            with st.expander(f"Section {i + 1}: {paragraph.title}"):
                st.write("**Expected content:**", paragraph.content)
                st.write("**Final content:**", paragraph.research.latest_summary[:300] + "..."
                if len(paragraph.research.latest_summary) > 300
                else paragraph.research.latest_summary)
                st.write("**Searches:**", paragraph.research.get_search_count())
                st.write("**Reflection iterations:**", paragraph.research.reflection_iteration)

        # Search history
        st.subheader("Search history")
        all_searches = []
        for paragraph in agent.state.paragraphs:
            all_searches.extend(paragraph.research.search_history)

        if all_searches:
            for i, search in enumerate(all_searches):
                with st.expander(f"Search {i + 1}: {search.query}"):
                    st.write("**URL:**", search.url)
                    st.write("**Title:**", search.title)
                    st.write("**Content preview:**",
                             search.content[:200] + "..." if len(search.content) > 200 else search.content)
                    if search.score:
                        st.write("**Relevance score:**", search.score)


if __name__ == "__main__":
    main()
