FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

WORKDIR /app

COPY requirements.cloud.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY agents ./agents
COPY pipeline.py ./pipeline.py

# Build-time safeguard: assert V2.2 matcher packages cleanly and legacy engines/packages are absent
RUN python -c "import importlib.util, agents.bim_v2_2_engine as e, pipeline as p; \
assert e.BIMV22Matcher.__name__ == 'BIMV22Matcher'; \
forbidden = ['qdrant_client', 'sentence_transformers', 'spacy', 'fastembed', 'agents.standardisation_agent', 'agents.industry_classification_agent', 'agents.dictionary_manager', 'agents.pipeline_cache', 'agents.bim_v2_1_engine']; \
bad = [m for m in forbidden if importlib.util.find_spec(m) is not None]; \
assert not bad, f'Legacy modules present in image: {bad}'; \
print('Verified clean BIM V2.2 classifier image build')"

ENTRYPOINT ["python", "pipeline.py"]
