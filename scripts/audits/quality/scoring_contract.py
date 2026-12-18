"""Historical absolute score on a 0–10 scale."""
import json
from pathlib import Path
BASE=Path(__file__).resolve().parent
ABSOLUTE_PROMPT_ID='rubric-free-absolute-artifact-quality-dimensions-0to10-v1'
_RUBRIC_FREE_ABSOLUTE_SCORE_INSTRUCTIONS=(BASE/"prompt.txt").read_text()
_ABSOLUTE_SCHEMA=json.loads((BASE/"schema.json").read_text())
def validate_verdict(value):
 if not isinstance(value,dict) or set(value)!={"score","explanation"} or type(value["score"]) is not int or not 0<=value["score"]<=10 or not isinstance(value["explanation"],str) or not value["explanation"].strip():
  raise ValueError("Invalid 0–10 overall verdict")
def normalize_score(score):
 if type(score) is not int or not 0<=score<=10: raise ValueError("Expected integer 0–10")
 return float(score*10)
