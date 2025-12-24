from pocketflow import Flow
# Import all node classes from nodes.py
from nodes import (
    FetchRepo,
    IdentifyAbstractions,
    AnalyzeRelationships,
    IntroNode,
    OrderChapters,
    WriteChapters,
    CapstoneNode,
    AppendixNode,
    CombineTutorial
)

def create_tutorial_flow():
    """Creates and returns the codebase tutorial generation flow."""

    # Instantiate nodes
    fetch_repo = FetchRepo()
    identify_abstractions = IdentifyAbstractions(max_retries=5, wait=20)
    analyze_relationships = AnalyzeRelationships(max_retries=5, wait=20)
    intro_node = IntroNode(max_retries=5, wait=20)
    order_chapters = OrderChapters(max_retries=5, wait=20)
    write_chapters = WriteChapters(max_retries=5, wait=20)  # This is a BatchNode
    capstone_node = CapstoneNode(max_retries=5, wait=20)
    appendix_node = AppendixNode(max_retries=5, wait=20)
    combine_tutorial = CombineTutorial()

    # Connect nodes in sequence based on the design
    fetch_repo >> identify_abstractions
    identify_abstractions >> analyze_relationships
    analyze_relationships >> intro_node
    intro_node >> order_chapters
    order_chapters >> write_chapters
    write_chapters >> capstone_node
    capstone_node >> appendix_node
    appendix_node >> combine_tutorial

    # Create the flow starting with FetchRepo
    tutorial_flow = Flow(start=fetch_repo)

    return tutorial_flow
