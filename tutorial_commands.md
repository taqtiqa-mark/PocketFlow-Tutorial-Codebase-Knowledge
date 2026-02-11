#!/bin/bash

# Define the list of org/repo slugs (add or modify as needed)
REPOS=(
    "org1/repo1"
    "org2/repo2"
    "username/repo3"
)

# Optional: comma-separated exclude patterns (customize or leave empty)
export EXCLUDE='"assets/*" "data/*" "images/*" "public/*" "static/*" "temp/*" "docs/*" "venv/*" ".venv/*" "*test*" "tests/*" "v1/*" "dist/*" "build/*" "experimental/*" "deprecated/*" "misc/*" "legacy/*" ".git/*" ".github/*" ".next/*" ".vscode/*" "obj/*" "bin/*" "node_modules/*" "*.log"'
export GITHUB=https://github.com

for repo in "${repos[@]}"; do
    # Extract organization/username and repository name for output directory
    org=$(echo "$repo" | cut -d"" -f1)
    reponame=$(echo "$repo" | cut -d"" -f2)
    
    echo "Processing $repo..."
    
    echo ./python main.py \
        --repo "$GITHUB/$repo" \
        --output "$org/$reponame" \
        --max-abstractions 20 \
        --exclude "$EXCLUDE"
done

echo "All repositories processed."
