# Judge Guide

## Проверка за 3 минуты
### 1. Поднимите API
```powershell
python -m pip install -e .
python -m hidden_service_miner.train_intent_model
$env:HSM_APP_MODE="internal_readonly"
$env:HSM_API_BEARER_TOKEN="demo-token"
uvicorn hidden_service_miner.api:app --host 127.0.0.1 --port 8000
```

### 2. Отправьте sample batch
```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/intake/eotinish-batch" ^
  -H "Authorization: Bearer demo-token" ^
  -F "actor=judge" ^
  -F "file=@samples/api_mwe_request.json;type=application/json"
```

### 3. Откройте shortlist
```powershell
curl.exe "http://127.0.0.1:8000/api/v1/recommendations"
```

## Что проверить в ответе
- есть `future_service_name`
- есть `intent_name`
- есть `split_method`
- есть `ai_reason`
- есть `prototype_titles`
- есть `representative_requests`
- есть `matched_services`

## Что именно доказывает реальный старт
- проект поднимает рабочий API
- API принимает входной пакет и возвращает осмысленный JSON
- AI разделяет широкую тему на конкретный сценарий
- решение остаётся `read-only`
- локальная модель работает без внешнего AI API

## Где смотреть архитектуру
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/architecture.svg](docs/architecture.svg)

## Docker
Если нужен только дополнительный smoke, можно поднять demo через Docker:
```powershell
docker compose --profile demo up --build
```
