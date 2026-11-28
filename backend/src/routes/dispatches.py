from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from src.repositories.batches import read_batch
from src.repositories.runs import get_run
from src.schemas.jobs import DispatchCreate, VesselReturn
from src.security.access import Actor, actor, can_write
from src.services.dispatch import (
    confirm_dispatch, find_dispatch_for_batch, list_dispatches, read_dispatch, return_vessels,
)


router = APIRouter(prefix="/api/dispatches", tags=["dispatch"])


@router.get("")
def index(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
          _current: Actor = Depends(actor)):
    return {"items": list_dispatches(limit, offset), "limit": limit, "offset": offset}


def _confirm(batch: dict, current: Actor, run_id: str | None):
    dispatch, created = confirm_dispatch(batch, current.email, run_id)
    return {"created": created, "dispatch": dispatch}


@router.post("/confirm")
def confirm(body: DispatchCreate, current: Actor = Depends(can_write)):
    """Confirm the trial dispatch for a batch, or return the one already confirmed.

    Retrying the same batch (even with another trial run) never books a second
    dispatch; the stored result is returned verbatim.
    """
    batch = read_batch(str(body.batch_id))
    if batch is None:
        raise HTTPException(404, "Input batch not found")
    run_id = str(body.run_id) if body.run_id else None
    if run_id is not None:
        _require_trial_run(run_id, batch["id"])
    return _confirm(batch, current, run_id)


def _require_trial_run(run_id: str, batch_id: str) -> dict:
    run = get_run(run_id)
    if run is None or run["input_id"] != batch_id:
        raise HTTPException(404, "Trial run not found for this batch")
    if run["status"] != "succeeded":
        raise HTTPException(409, "Trial run has not produced candidates yet")
    return run


@router.get("/batch/{batch_id}", dependencies=[Depends(actor)])
def by_batch(batch_id: UUID):
    dispatch = find_dispatch_for_batch(str(batch_id))
    if dispatch is None:
        raise HTTPException(404, "No dispatch confirmed for this batch")
    return dispatch


@router.get("/{dispatch_id}", dependencies=[Depends(actor)])
def detail(dispatch_id: UUID):
    dispatch = read_dispatch(str(dispatch_id))
    if dispatch is None:
        raise HTTPException(404, "Dispatch not found")
    return dispatch


@router.post("/{dispatch_id}/return")
def release(dispatch_id: UUID, body: VesselReturn | None = None,
            current: Actor = Depends(can_write)):
    """Return vessels held by this dispatch only, leaving every other batch alone."""
    vessel_ids = body.vessel_ids if body else None
    dispatch = return_vessels(str(dispatch_id), current.email, vessel_ids)
    if dispatch is None:
        raise HTTPException(404, "Dispatch not found")
    return dispatch
