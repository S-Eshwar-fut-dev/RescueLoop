"""Create a dedicated sandbox tenant. Prints credentials only to your local terminal."""
import json,urllib.request
name=input("Sandbox tenant name: ").strip() or "RescueLoop pilot"
req=urllib.request.Request("https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants",headers={"Content-Type":"application/json"},data=json.dumps({"name":name}).encode())
with urllib.request.urlopen(req,timeout=30) as r:
    response=json.load(r)
print("Private TMS key (store in .env or deployment secrets, never commit):")
print(response["api_key"])
