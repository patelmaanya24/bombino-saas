import os
import json

def write_file(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(content.strip() + '\n')

def generate_repo():
    print("Generating repo...")
    # Generate API Main
    write_file("apps/api/main.py", """
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import routers

app = FastAPI(title="Bombino Belts API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
def health_check():
    return {"status": "ok"}
""")
    
    # Write package.json for monorepo
    write_file("package.json", json.dumps({
        "name": "bombino-saas",
        "private": True,
        "workspaces": ["apps/*", "packages/*", "services/*"]
    }, indent=2))
    
    # generate README
    write_file("README.md", "# Bombino Belts SaaS\n\nEnterprise Inventory Management System.")
    
    print("Done!")

if __name__ == "__main__":
    generate_repo()
