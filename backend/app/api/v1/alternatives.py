import logging
import re
from typing import List

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.v1.auth import get_current_user
from app.models.models import User

router = APIRouter()
logger = logging.getLogger(__name__)

_SAFE_DRUG_NAME_RE = re.compile(r"^[A-Za-z0-9\s\-+().,/]{1,100}$")


class AlternativeDrug(BaseModel):
    brand_name: str
    generic_name: str
    pharm_class: List[str]
    route: List[str]


class AlternativesResponse(BaseModel):
    drug_searched: str
    alternatives: List[AlternativeDrug]


@router.get("/", response_model=AlternativesResponse)
async def get_alternatives(
    drug_name: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(5, ge=1, le=20),
    current_user: User = Depends(get_current_user),
):
    """
    Fetch drug alternatives based on pharmacologic class using the openFDA API.
    Requires authentication and safely URL-encodes upstream query parameters.
    """
    cleaned_drug = drug_name.strip()
    if not cleaned_drug or not _SAFE_DRUG_NAME_RE.match(cleaned_drug):
        raise HTTPException(status_code=400, detail="Invalid drug name format.")

    escaped_drug = cleaned_drug.replace('"', "")
    base_url = "https://api.fda.gov/drug/label.json"

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            response = await client.get(
                base_url,
                params={"search": f'openfda.generic_name:"{escaped_drug}"', "limit": 1},
            )
            if response.status_code != 200:
                response = await client.get(
                    base_url,
                    params={"search": f'openfda.brand_name:"{escaped_drug}"', "limit": 1},
                )

            if response.status_code != 200:
                raise HTTPException(status_code=404, detail="Drug not found in openFDA database.")

            data = response.json()
            results = data.get("results", [])
            if not results:
                raise HTTPException(status_code=404, detail="Drug not found in openFDA database.")

            drug_info = results[0].get("openfda", {})
            pharm_classes = drug_info.get("pharm_class_epc", [])

            if not pharm_classes:
                pharm_classes = drug_info.get("pharm_class_moa", []) + drug_info.get("pharm_class_pe", [])

            if not pharm_classes:
                raise HTTPException(status_code=404, detail="Could not determine pharmacologic class for alternatives.")

            primary_class = str(pharm_classes[0]).replace('"', "")

            alt_response = await client.get(
                base_url,
                params={
                    "search": f'openfda.pharm_class_epc:"{primary_class}" AND NOT openfda.generic_name:"{escaped_drug}"',
                    "limit": limit,
                },
            )

            alternatives: List[AlternativeDrug] = []
            if alt_response.status_code == 200:
                alt_data = alt_response.json()
                for item in alt_data.get("results", []):
                    openfda = item.get("openfda", {})

                    brand_name = openfda.get("brand_name", ["Unknown"])[0]
                    generic = openfda.get("generic_name", ["Unknown"])[0]
                    route = openfda.get("route", ["Unknown"])
                    p_class = openfda.get("pharm_class_epc", [primary_class])

                    if not any(a.generic_name.lower() == generic.lower() for a in alternatives):
                        alternatives.append(
                            AlternativeDrug(
                                brand_name=brand_name,
                                generic_name=generic,
                                pharm_class=p_class,
                                route=route,
                            )
                        )

            return AlternativesResponse(
                drug_searched=cleaned_drug,
                alternatives=alternatives,
            )

        except httpx.RequestError as e:
            logger.error(f"Error communicating with openFDA API: {e}")
            raise HTTPException(status_code=503, detail="Failed to connect to FDA database.")
