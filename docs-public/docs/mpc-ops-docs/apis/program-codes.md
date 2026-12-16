# Program Codes API

The Program Codes API can provide the complete set of "program codes" for a given 
[observatory code](../observatory-and-program-codes/observatory-codes.md) ("obscode"). 
A program code is a unique identifier for a specific observing program at an observatory.
The API can also provide a list of all program codes recognized by the MPC. 

These codes are also available in the 
[Explorer](https://data.minorplanetcenter.net/explorer/?tab=Lists&list=Program+Codes)
and in [this documentation](../observatory-and-program-codes/program-codes.md).

## Endpoint

```
https://data.minorplanetcenter.net/api/program-codes
```

**Method:** POST

## Input Format

The API accepts a JSON object with the following fields:

| field           | description                       | format                    | required | default |                                                                        
|-----------------|-----------------------------------|---------------------------| --- | --- |
| `obscode`         | Observatory code                  | string                    | No | None |
| `program_code`         | Program code                      | string                    | No | None |
| `program_code_base62`  | Program code in base-62 (ADES)    | string                    | No | None |
| `contact_name`  | Contact name    | string                    | No | None |

!!! note
    If no parameters are provided, the API will return all program codes recognized by the MPC.
    For each of the parameters, if a value is provided, the API will return 
    only the program codes that match that value.

## Response Format

The API returns a JSON object with the following fields:

| Field     | Type| Description|
|-----------|---|---|
| `request` | `dict`  | The input parameters supplied to the API. |
| `response` | `list[dict]` | The API response containing the program codes (see below). |

A program code is represented as a JSON object with the following fields:

| Field     | Type| Description|
|-----------|---|---|
| `obscode` | string  | The program code's observatory code. E.g., '310'. |
| `program_code` | string | The program code's MPC1992 code. E.g., `00`. |
| `program_code_base62` | string | The program code's ADES code. E.g., `0`. |
| `contact_name` | string | Whether the program code is deprecated. |
| `coinvestigators` | string | Whether the program code is deprecated. |

## Examples

Note that a Python Notebook tutorial is also available [here](../../../tutorials/notebooks/mpc_tutorial_api_program_codes/).

### Python

#### To get all program codes recognized by the MPC:
```python
import requests
import json
import sys

# An empty payload will return all program codes recognized by the MPC.
response = requests.post("https://data.minorplanetcenter.net/api/program-codes", json={})
response.raise_for_status()
json.dump(response.json(), sys.stdout, indent=4)
```

#### To get all observatories with a specific program code, e.g., '00':
```python
payload = {"program_code_base62": "00"}
response = requests.post("https://data.minorplanetcenter.net/api/program-codes", json=payload)
response.raise_for_status()
json.dump(response.json(), sys.stdout, indent=4)
```

#### To get a specific observatory's program code by its obs80 code, e.g., '0':
```python
payload = {"obscode": "675", "program_code": "0"}
response = requests.post("https://data.minorplanetcenter.net/api/program-codes", json=payload)
response.raise_for_status()
json.dump(response.json(), sys.stdout, indent=4)
```

##### Example output for the above request:
```json
{
    "request": {
        "contact_name": null,
        "obscode": "675",
        "program_code": "0",
        "program_code_base62": null
    },
    "response": [
        {
            "coinvestigators": "",
            "contact_name": "P. Weissman",
            "obscode": "675",
            "program_code": "0",
            "program_code_base62": "00"
        }
    ]
}
```

### cURL

```bash
curl -X POST \
  https://data.minorplanetcenter.net/api/program-codes \
  -H "Content-type: application/json" \
  -d '{"obscode": "675"}'
```

## See Also

<div class="contents-grid"></div>

- [Program Codes API Tutorial](../../../tutorials/notebooks/mpc_tutorial_api_program_codes/)
- [The Explorer's list of program codes](https://data.minorplanetcenter.net/explorer/?tab=Lists&list=Program+Codes)
- [The Explorer's list of observatory codes](https://data.minorplanetcenter.net/explorer/?tab=Lists&list=Observatory+Codes)
- [Observatory Code API](obscodes.md)
