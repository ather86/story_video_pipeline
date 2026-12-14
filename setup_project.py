import os

def create_project_structure():
    # Root directory name
    root = "FinViz-Pipeline"
    
    # Define the folder structure
    folders = [
        "assets",
        "data",
        "output",
        "src"
    ]
    
    # Define the initial files with some boilerplate content
    files = {
        "requirements.txt": "aiohttp\nstreamlit",
        ".env": "OLLAMA_URL=http://localhost:11434/api/generate\nCOMFY_URL=http://localhost:8188/prompt",
        "README.md": """# FinViz-Pipeline

Goal: Automate high-end Banking & IT visual content.

## Setup
1. **Install Mermaid CLI:** This is required to generate diagrams.
   ```bash
   npm install -g @mermaid-js/mermaid-cli
   ```
2. **Install Python dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
3. **Run local services:** Ensure Ollama & ComfyUI are running locally.""",
        "src/parser.py": "# Logic: Text-to-Mermaid (Ollama)\nimport aiohttp\n\nclass BankingParser:\n    def __init__(self, model='llama3.2'):\n        self.url = 'http://localhost:11434/api/generate'\n        self.model = model",
        "src/generator.py": "# Visual: Mermaid-to-PNG",
        "src/comfy_styler.py": "# Style: PNG-to-Fintech Visual (ComfyUI API)",
        "src/main.py": "# The Pipeline Orchestrator\n\ndef main():\n    print('FinViz-Pipeline initialized!')\n\nif __name__ == '__main__':\n    main()"
    }

    print(f"--- Building {root} Project Structure ---")

    # Create directories
    for folder in folders:
        path = os.path.join(root, folder)
        os.makedirs(path, exist_ok=True)
        print(f"Created folder: {path}")

    # Create files
    for file_path, content in files.items():
        full_path = os.path.join(root, file_path)
        with open(full_path, "w") as f:
            f.write(content)
        print(f"Created file: {full_path}")

    print("\n✅ Setup Complete! Open the folder in VS Code to start.")

if __name__ == "__main__":
    create_project_structure()