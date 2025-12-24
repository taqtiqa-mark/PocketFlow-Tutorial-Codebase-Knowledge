import os
import re
import yaml
from pocketflow import Node, BatchNode
from utils.crawl_github_files import crawl_github_files
from utils.call_llm import call_llm
from utils.crawl_local_files import crawl_local_files


# Helper to clean LLM response for YAML parsing
def clean_yaml_response(resp):
    resp = resp.strip()
    if resp.startswith('```yaml'):
        resp = resp[7:].strip()
        if resp.endswith('```'):
            resp = resp[:-3].strip()
    elif resp.startswith('```'):
        resp = resp[3:].strip()
        if resp.endswith('```'):
            resp = resp[:-3].strip()
    return resp


# Helper to get content for specific file indices
def get_content_for_indices(files_data, indices):
    content_map = {}
    for i in indices:
        if 0 <= i < len(files_data):
            path, content = files_data[i]
            content_map[f"{i} # {path}"] = (
                content  # Use index + path as key for context
            )
    return content_map


class FetchRepo(Node):
    def prep(self, shared):
        repo_url = shared.get("repo_url")
        local_dir = shared.get("local_dir")
        project_name = shared.get("project_name")

        if not project_name:
            # Basic name derivation from URL or directory
            if repo_url:
                project_name = repo_url.split("/")[-1].replace(".git", "")
            else:
                project_name = os.path.basename(os.path.abspath(local_dir))
            shared["project_name"] = project_name

        # Get file patterns directly from shared
        include_patterns = shared["include_patterns"]
        exclude_patterns = shared["exclude_patterns"]
        max_file_size = shared["max_file_size"]

        return {
            "repo_url": repo_url,
            "local_dir": local_dir,
            "token": shared.get("github_token"),
            "include_patterns": include_patterns,
            "exclude_patterns": exclude_patterns,
            "max_file_size": max_file_size,
            "use_relative_paths": True,
        }

    def exec(self, prep_res):
        if prep_res["repo_url"]:
            print(f"Crawling repository: {prep_res['repo_url']}...")
            result = crawl_github_files(
                repo_url=prep_res["repo_url"],
                token=prep_res["token"],
                include_patterns=prep_res["include_patterns"],
                exclude_patterns=prep_res["exclude_patterns"],
                max_file_size=prep_res["max_file_size"],
                use_relative_paths=prep_res["use_relative_paths"],
            )
        else:
            print(f"Crawling directory: {prep_res['local_dir']}...")

            result = crawl_local_files(
                directory=prep_res["local_dir"],
                include_patterns=prep_res["include_patterns"],
                exclude_patterns=prep_res["exclude_patterns"],
                max_file_size=prep_res["max_file_size"],
                use_relative_paths=prep_res["use_relative_paths"]
            )

        # Convert dict to list of tuples: [(path, content), ...]
        files_list = list(result.get("files", {}).items())
        if len(files_list) == 0:
            raise (ValueError("Failed to fetch files"))
        print(f"Fetched {len(files_list)} files.")
        return files_list

    def post(self, shared, prep_res, exec_res):
        shared["files"] = exec_res  # List of (path, content) tuples


class IdentifyAbstractions(Node):
    def prep(self, shared):
        files_data = shared["files"]
        project_name = shared["project_name"]  # Get project name
        language = shared.get("language", "english")  # Get language
        use_cache = shared.get("use_cache", True)  # Get use_cache flag, default to True
        max_abstraction_num = shared.get("max_abstraction_num", 10)  # Get max_abstraction_num, default to 10

        # Helper to create context from files, respecting limits (basic example)
        def create_llm_context(files_data):
            context = ""
            file_info = []  # Store tuples of (index, path)
            for i, (path, content) in enumerate(files_data):
                entry = f"--- File Index {i}: {path} ---\n{content}\n\n"
                if len(context + entry) > 50000:  # Arbitrary limit for demo
                    break
                context += entry
                file_info.append((i, path))

            return context, file_info

        context, file_info = create_llm_context(files_data)

        return {
            "context": context,
            "project_name": project_name,
            "file_info": file_info,
            "language": language,
            "use_cache": use_cache,
            "max_abstraction_num": max_abstraction_num,
        }

    def exec(self, prep_res):
        context = prep_res["context"]
        project_name = prep_res["project_name"]
        file_info = prep_res["file_info"]
        language = prep_res["language"]
        use_cache = prep_res["use_cache"]
        max_abstraction_num = prep_res["max_abstraction_num"]

        # Construct prompt
        prompt = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education. The current date is December 11, 2025.

Given this codebase for {project_name}, identify the key abstractions in the codebase. The abstractions can be classes, functions, modules, or other high-level concepts that are central to the codebase.

Output a YAML list of abstractions, with each abstraction having:
- name: The name of the abstraction (e.g., "User Authentication Module")
- description: A brief description of the abstraction (enclose in double quotes if it contains colons or special YAML characters)
- files: A list of file indices that are relevant to this abstraction (e.g., [0, 1, 2])

Limit to at most {max_abstraction_num} abstractions.

Codebase context:
{context}
"""

        if language != "english":
            prompt += f" Output all content in {language}."

        # Call LLM
        response = call_llm(prompt, use_cache=use_cache)
        print(f"LLM response for abstractions: {response[:200]}...")  # Truncated print

        # Clean response
        response = clean_yaml_response(response)

        # Parse YAML response
        try:
            abstractions = yaml.safe_load(response)
            if not isinstance(abstractions, list):
                raise ValueError("Response is not a YAML list")
        except Exception as e:
            raise ValueError(f"Failed to parse abstractions YAML: {e}")

        # Validate and enrich abstractions with file paths
        enriched_abstractions = []
        for abs in abstractions:
            indices = abs.get("files", [])
            paths = [file_info[i][1] for i in indices if 0 <= i < len(file_info)]
            enriched_abstractions.append(
                {
                    "name": abs["name"],
                    "description": abs["description"],
                    "files": indices,
                    "paths": paths,
                }
            )

        return enriched_abstractions

    def post(self, shared, prep_res, exec_res):
        shared["abstractions"] = exec_res


class AnalyzeRelationships(Node):
    def prep(self, shared):
        abstractions = shared["abstractions"]
        files_data = shared["files"]
        project_name = shared["project_name"]
        language = shared.get("language", "english")
        use_cache = shared.get("use_cache", True)

        # Create context with all files (or sampled if too many)
        context = ""
        for i, (path, content) in enumerate(files_data):
            context += f"--- File Index {i}: {path} ---\n{content}\n\n"

        # Abstractions as YAML for context
        abstractions_yaml = yaml.dump(abstractions, sort_keys=False)

        return {
            "context": context,
            "abstractions_yaml": abstractions_yaml,
            "project_name": project_name,
            "language": language,
            "use_cache": use_cache,
        }

    def exec(self, prep_res):
        context = prep_res["context"]
        abstractions_yaml = prep_res["abstractions_yaml"]
        project_name = prep_res["project_name"]
        language = prep_res["language"]
        use_cache = prep_res["use_cache"]

        prompt = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education. The current date is December 11, 2025.

Given the abstractions for {project_name}:
{abstractions_yaml}

And the codebase context:
{context}

Analyze the relationships between these abstractions. Output in YAML:
- summary: A brief summary of the overall architecture (enclose in double quotes if it contains colons or special YAML characters)
- relationships: A list of relationships, each with:
  - from: Abstraction name
  - to: Abstraction name
  - type: Relationship type (e.g., "uses", "implements", "depends_on")
  - description: Brief description (enclose in double quotes if it contains colons or special YAML characters)
- mermaid: A Mermaid flowchart code representing the relationships (e.g., flowchart TD\nA --> B)
"""

        if language != "english":
            prompt += f" Output all content in {language}."

        response = call_llm(prompt, use_cache=use_cache)
        print(f"LLM response for relationships: {response[:200]}...")

        # Clean response
        response = clean_yaml_response(response)

        try:
            data = yaml.safe_load(response)
            if not isinstance(data, dict):
                raise ValueError("Response is not a YAML dict")
        except Exception as e:
            raise ValueError(f"Failed to parse relationships YAML: {e}")

        return data

    def post(self, shared, prep_res, exec_res):
        shared["relationships"] = exec_res


class OrderChapters(Node):
    def prep(self, shared):
        abstractions = shared["abstractions"]
        relationships = shared["relationships"]
        project_name = shared["project_name"]
        language = shared.get("language", "english")
        use_cache = shared.get("use_cache", True)

        abstractions_yaml = yaml.dump(abstractions, sort_keys=False)
        relationships_yaml = yaml.dump(relationships, sort_keys=False)

        return {
            "abstractions_yaml": abstractions_yaml,
            "relationships_yaml": relationships_yaml,
            "project_name": project_name,
            "language": language,
            "use_cache": use_cache,
        }

    def exec(self, prep_res):
        abstractions_yaml = prep_res["abstractions_yaml"]
        relationships_yaml = prep_res["relationships_yaml"]
        project_name = prep_res["project_name"]
        language = prep_res["language"]
        use_cache = prep_res["use_cache"]

        prompt = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education. The current date is December 11, 2025.

Given abstractions for {project_name}:
{abstractions_yaml}

And relationships:
{relationships_yaml}

Determine a logical chapter order for a tutorial. Output a YAML list of abstraction indices (0-based) in the recommended order.
"""

        if language != "english":
            prompt += f" Output all content in {language}."

        response = call_llm(prompt, use_cache=use_cache)
        print(f"LLM response for chapter order: {response[:200]}...")

        # Clean response
        response = clean_yaml_response(response)

        try:
            order = yaml.safe_load(response)
            if not isinstance(order, list):
                raise ValueError("Response is not a YAML list")
        except Exception as e:
            raise ValueError(f"Failed to parse chapter order YAML: {e}")

        return order

    def post(self, shared, prep_res, exec_res):
        shared["chapter_order"] = exec_res


class WriteChapters(BatchNode):
    def prep(self, shared):
        abstractions = shared["abstractions"]
        files_data = shared["files"]
        relationships = shared["relationships"]
        chapter_order = shared["chapter_order"]
        project_name = shared["project_name"]
        language = shared.get("language", "english")
        use_cache = shared.get("use_cache", True)

        # Prepare batch inputs: one per chapter
        batch_inputs = []
        for chapter_index, abs_index in enumerate(chapter_order):
            if 0 <= abs_index < len(abstractions):
                abs_data = abstractions[abs_index]
                # Get content for relevant files
                content_map = get_content_for_indices(files_data, abs_data["files"])

                # Relationships YAML
                relationships_yaml = yaml.dump(relationships, sort_keys=False)

                batch_inputs.append(
                    {
                        "chapter_index": chapter_index,
                        "abstraction": abs_data,
                        "content_map": content_map,
                        "relationships_yaml": relationships_yaml,
                        "project_name": project_name,
                        "language": language,
                        "use_cache": use_cache,
                    }
                )
            else:
                print(
                    f"Warning: Invalid abstraction index {abs_index} in chapter order. Skipping."
                )

        return batch_inputs  # List of dicts for batch processing

    def exec(self, prep_res):
        # prep_res is a single dict for one batch item
        chapter_index = prep_res["chapter_index"]
        abstraction = prep_res["abstraction"]
        content_map = prep_res["content_map"]
        relationships_yaml = prep_res["relationships_yaml"]
        project_name = prep_res["project_name"]
        language = prep_res["language"]
        use_cache = prep_res["use_cache"]

        # Convert content_map to string context
        context = ""
        for key, content in content_map.items():
            context += f"--- {key} ---\n{content}\n\n"

        prompt_template = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education. The current date is December 11, 2025.

Write a tutorial chapter for the abstraction "{abstraction['name']}" in {project_name}.

Structure the chapter as follows:
# Chapter {chapter_index + 1}: {abstraction['name']}

## Why {abstraction['name']}? A Simple Story

[Engaging story/analogy explaining the purpose]

## Key Ideas, Step by Step

[Numbered list of core concepts]

## Concept Explanations

[Unpack key abstractions, traits, generics, etc., with explanations suitable for the language]

## Hands-On: Using {abstraction['name']}

[Code snippets with explanations]

## Exercises

[After Hands-On: Interactive exercises, e.g., "Try modifying this snippet to..."]

## Under the Hood: Step-by-Step Flow

[Sequence diagram or explanation]

## Deeper Dive: The Code

[Code excerpts with annotations]

## Best Practices

[Language-specific best practices, e.g., error handling, idioms. Ensure code snippets use safe code with error handling, no unchecked operations like .unwrap() equivalents]

## Real-World Example from Tests

[Examples from codebase tests]

## Wrap-Up

[Summary, next chapter tease]

## Common Pitfalls

[In Wrap-Up: List potential mistakes and how to avoid]

Use varied analogies and include quizzes where fitting to promote engagement.

Reference relationships:
{relationships_yaml}

File contents:
{context}
"""

        if language != "english":
            prompt_template += f" Output the entire chapter in {language}."

        response = call_llm(prompt_template, use_cache=use_cache)
        print(
            f"LLM response for chapter {chapter_index + 1}: {response[:200]}..."
        )

        return response  # Raw chapter Markdown

    def post(self, shared, prep_res, exec_res):
        # exec_res is list of chapter contents
        shared["chapters"] = exec_res


class CombineTutorial(Node):
    def prep(self, shared):
        project_name = shared["project_name"]
        repo_url = shared.get("repo_url", "")  # Fallback if not set
        abstractions = shared["abstractions"]
        relationships_data = shared["relationships"]
        chapter_order = shared["chapter_order"]
        chapters_content = shared["chapters"]
        output_dir = shared["output_dir"]
        language = shared.get("language", "english")

        # Derive output path
        output_path = os.path.join(output_dir, project_name.lower().replace(" ", "_"))

        # Use relationships for summary and mermaid (potentially translated)
        summary = relationships_data.get("summary", "")
        mermaid_diagram = relationships_data.get("mermaid", "")

        # Start index.md content (keep fixed strings in English where appropriate)
        index_content = f"# Tutorial: {project_name}\n\n"
        index_content += f"{relationships_data['summary']}\n\n"  # Use the potentially translated summary directly
        # Keep fixed strings in English
        index_content += f"**Source Repository:** [{repo_url}]({repo_url})\n\n"

        # Add Mermaid diagram for relationships (diagram itself uses potentially translated names/labels)
        index_content += "```mermaid\n"
        index_content += mermaid_diagram + "\n"
        index_content += "```\n\n"

        # Keep fixed strings in English
        index_content += f"## Chapters\n\n"

        chapter_files = []
        # Generate chapter links based on the determined order, using potentially translated names
        for i, abstraction_index in enumerate(chapter_order):
            # Ensure index is valid and we have content for it
            if 0 <= abstraction_index < len(abstractions) and i < len(chapters_content):
                abstraction_name = abstractions[abstraction_index][
                    "name"
                ]  # Potentially translated name
                # Sanitize potentially translated name for filename
                safe_name = "".join(
                    c if c.isalnum() else "_" for c in abstraction_name
                ).lower()
                filename = f"{i+1:02d}_{safe_name}.md"
                index_content += f"{i+1}. [{abstraction_name}]({filename})\n"  # Use potentially translated name in link text

                # Add attribution to chapter content (using English fixed string)
                chapter_content = chapters_content[i]  # Potentially translated content
                if not chapter_content.endswith("\n\n"):
                    chapter_content += "\n\n"
                # Keep fixed strings in English
                chapter_content += f"---\n\nGenerated by [AI Codebase Knowledge Builder](https://github.com/The-Pocket/Tutorial-Codebase-Knowledge)"

                # Store filename and corresponding content
                chapter_files.append({"filename": filename, "content": chapter_content})
            else:
                print(
                    f"Warning: Mismatch between chapter order, abstractions, or content at index {i} (abstraction index {abstraction_index}). Skipping file generation for this entry."
                )

        # Add attribution to index content (using English fixed string)
        index_content += f"\n\n---\n\nGenerated by [AI Codebase Knowledge Builder](https://github.com/The-Pocket/Tutorial-Codebase-Knowledge)"

        return {
            "output_path": output_path,
            "index_content": index_content,
            "chapter_files": chapter_files,  # List of {"filename": str, "content": str}
        }

    def exec(self, prep_res):
        output_path = prep_res["output_path"]
        index_content = prep_res["index_content"]
        chapter_files = prep_res["chapter_files"]

        print(f"Combining tutorial into directory: {output_path}")
        # Rely on Node's built-in retry/fallback
        os.makedirs(output_path, exist_ok=True)

        # Write index.md
        index_filepath = os.path.join(output_path, "index.md")
        with open(index_filepath, "w", encoding="utf-8") as f:
            f.write(index_content)
        print(f"  - Wrote {index_filepath}")

        # Write chapter files
        for chapter_info in chapter_files:
            chapter_filepath = os.path.join(output_path, chapter_info["filename"])
            with open(chapter_filepath, "w", encoding="utf-8") as f:
                f.write(chapter_info["content"])
            print(f"  - Wrote {chapter_filepath}")

        return output_path  # Return the final path

    def post(self, shared, prep_res, exec_res):
        shared["final_output_dir"] = exec_res  # Store the output path
        print(f"\nTutorial generation complete! Files are in: {exec_res}")


class IntroNode(Node):
    def prep(self, shared):
        project_name = shared["project_name"]
        language = shared.get("language", "english")
        files = shared["files"]
        abstractions = shared["abstractions"]
        relationships = shared["relationships"]
        use_cache = shared.get("use_cache", True)

        # Create context from files (limited)
        context = ""
        for path, content in files[:10]:  # Limit to first 10 for brevity
            context += f"--- {path} ---\n{content[:1000]}\n\n"  # Truncate content

        abstractions_yaml = yaml.dump(abstractions, sort_keys=False)
        relationships_yaml = yaml.dump(relationships, sort_keys=False)

        return {
            "project_name": project_name,
            "language": language,
            "context": context,
            "abstractions_yaml": abstractions_yaml,
            "relationships_yaml": relationships_yaml,
            "use_cache": use_cache,
        }

    def exec(self, prep_res):
        project_name = prep_res["project_name"]
        language = prep_res["language"]
        context = prep_res["context"]
        abstractions_yaml = prep_res["abstractions_yaml"]
        relationships_yaml = prep_res["relationships_yaml"]
        use_cache = prep_res["use_cache"]

        prompt = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education. The current date is December 11, 2025.

Generate Chapter 0: Introduction for the {project_name} tutorial.

Structure:
# Chapter 0: Introduction

## Why This Library?

[Purpose, use cases, e.g., P2P broadcasting in chat apps]

## Key Concepts

[High-level concepts with glossary, e.g., define terms like commitment, LRU]

## Setup Hands-On

[Installation (Cargo.toml for Rust, etc.), dependencies, running examples]

## Architecture Overview

[Overview with Mermaid diagram from relationships]

Include a best practices primer for the codebase's language.

Use varied analogies and quizzes where fitting for engagement.

Abstractions: {abstractions_yaml}
Relationships: {relationships_yaml}
Sample files: {context}
"""

        if language != "english":
            prompt += f" Output the entire chapter in {language}."

        response = call_llm(prompt, use_cache=use_cache)
        print(f"LLM response for introduction: {response[:200]}...")

        return response

    def post(self, shared, prep_res, exec_res):
        shared["intro_content"] = exec_res


class CapstoneNode(Node):
    def prep(self, shared):
        project_name = shared["project_name"]
        language = shared.get("language", "english")
        files = shared["files"]
        abstractions = shared["abstractions"]
        relationships = shared["relationships"]
        chapters = shared["chapters"]
        use_cache = shared.get("use_cache", True)

        # Full context
        context = ""
        for path, content in files:
            context += f"--- {path} ---\n{content}\n\n"

        abstractions_yaml = yaml.dump(abstractions, sort_keys=False)
        relationships_yaml = yaml.dump(relationships, sort_keys=False)
        chapters_summary = "\n".join([ch[:200] for ch in chapters])  # Summarize chapters

        return {
            "project_name": project_name,
            "language": language,
            "context": context,
            "abstractions_yaml": abstractions_yaml,
            "relationships_yaml": relationships_yaml,
            "chapters_summary": chapters_summary,
            "use_cache": use_cache,
        }

    def exec(self, prep_res):
        project_name = prep_res["project_name"]
        language = prep_res["language"]
        context = prep_res["context"]
        abstractions_yaml = prep_res["abstractions_yaml"]
        relationships_yaml = prep_res["relationships_yaml"]
        chapters_summary = prep_res["chapters_summary"]
        use_cache = prep_res["use_cache"]

        prompt = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education.

Generate Chapter 9: Putting It All Together for {project_name}.

Create an end-to-end runnable example tying all abstractions. Include:

- Full code with comments and error handling
- Language-specific setup (e.g., dependencies)
- Running instructions
- Explanations linking back to chapters

Use safe code with error handling.

Use varied analogies and quizzes for engagement.

Abstractions: {abstractions_yaml}
Relationships: {relationships_yaml}
Chapters summary: {chapters_summary}
Codebase: {context}
"""

        if language != "english":
            prompt += f" Output the entire chapter in {language}."

        response = call_llm(prompt, use_cache=use_cache)
        print(f"LLM response for capstone: {response[:200]}...")

        return response

    def post(self, shared, prep_res, exec_res):
        shared["capstone_content"] = exec_res


class AppendixNode(Node):
    def prep(self, shared):
        project_name = shared["project_name"]
        language = shared.get("language", "english")
        files = shared["files"]
        use_cache = shared.get("use_cache", True)

        # Filter test-related files
        test_context = ""
        for path, content in files:
            if "test" in path.lower() or "fuzz" in path.lower():
                test_context += f"--- {path} ---\n{content}\n\n"

        return {
            "project_name": project_name,
            "language": language,
            "test_context": test_context,
            "use_cache": use_cache,
        }

    def exec(self, prep_res):
        project_name = prep_res["project_name"]
        language = prep_res["language"]
        test_context = prep_res["test_context"]
        use_cache = prep_res["use_cache"]

        prompt = f"""
You are a world-class software engineer and educator. Your audience is intelligent adults with a generic university undergraduate level education.

Generate Appendix A: Advanced Testing and Contributing for {project_name}.

Cover:
- Testing/fuzzing if present (how to run, customize)
- Contributing guidelines (e.g., pull requests, adding features)

Analyze test files: {test_context}

Use varied analogies and quizzes for engagement.
"""

        if language != "english":
            prompt += f" Output the entire appendix in {language}."

        response = call_llm(prompt, use_cache=use_cache)
        print(f"LLM response for appendix: {response[:200]}...")

        return response

    def post(self, shared, prep_res, exec_res):
        shared["appendix_content"] = exec_res
