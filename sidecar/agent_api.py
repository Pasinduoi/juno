"""HTTP routes for the agent. main.py protects them with the app's token."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import agent_files
from agent import manager

router = APIRouter(prefix="/agent")


class NewRun(BaseModel):
    task: str
    folders: list[str] | None = None
    level: str | None = None
    files: list[str] = []  # dropped on the task


class Prepare(BaseModel):
    folders: list[str] | None = None
    level: str | None = None


class Reply(BaseModel):
    text: str
    quote: str = Field("", max_length=4000)  # part of an answer that it is about


class Undo(BaseModel):
    force: bool = False  # also files that changed after the task


class OpenFile(BaseModel):
    index: int  # in the task's list of changes
    show: bool = False  # in its folder


class Decision(BaseModel):
    decision: str
    note: str = ""


class AgentSettings(BaseModel):
    folders: list[str]
    level: str


class MemorySettings(BaseModel):
    saving: bool


def _try(action: Callable, *args, **named):
    try:
        return action(*args, **named)
    except KeyError as exc:
        raise HTTPException(404, "That no longer exists.") from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/state")
def state(rev: int = -1) -> dict:
    return {"rev": rev, "same": True} if rev == manager.rev else manager.state()


@router.get("/runs/{run_id}")
def run(run_id: str) -> dict:
    return _try(lambda: manager.runs[run_id].data)


@router.post("/runs")
def add(body: NewRun) -> dict:
    return {"id": _try(manager.add, body.task, body.folders, body.level, files=body.files)["id"]}


@router.post("/prepare")
def prepare(body: Prepare) -> dict:
    """The user has begun to type a task."""
    _try(manager.prepare_typed, body.folders, body.level)
    return {"ok": True}


@router.post("/runs/{run_id}/reply")
def reply(run_id: str, body: Reply) -> dict:
    _try(manager.reply, run_id, body.text, quote=body.quote)
    return {"ok": True}


@router.post("/runs/{run_id}/stop")
def stop(run_id: str) -> dict:
    _try(manager.stop, run_id)
    return {"ok": True}


@router.post("/runs/{run_id}/seen")
def seen(run_id: str) -> dict:
    _try(manager.see, run_id)
    return {"ok": True}


@router.delete("/runs/{run_id}")
def delete(run_id: str) -> dict:
    _try(manager.delete, run_id)
    return {"ok": True}


@router.post("/runs/{run_id}/undo")
def undo(run_id: str, body: Undo) -> dict:
    return _try(manager.undo, run_id, body.force)


@router.post("/runs/{run_id}/open")
def open_file(run_id: str, body: OpenFile) -> dict:
    return _try(lambda: agent_files.open_change(manager.runs[run_id].data, body.index, body.show))


@router.delete("/kept/{run_id}")
def drop_kept(run_id: str) -> dict:
    _try(manager.drop_kept, run_id)
    return {"ok": True}


@router.post("/approvals/{approval_id}")
def decide(approval_id: str, body: Decision) -> dict:
    if not _try(manager.decide, approval_id, body.decision, body.note):
        raise HTTPException(409, "This question has already been answered.")
    return {"ok": True}


@router.put("/settings")
def settings(body: AgentSettings) -> dict:
    _try(manager.save_settings, body.folders, body.level)
    return {"ok": True}


@router.post("/memory/folder")
def memory_folder() -> dict:
    _try(manager.memory.show)
    return {"ok": True}


@router.post("/memory/undo/{change_id}")
def undo_memory(change_id: str) -> dict:
    _try(manager.memory.undo, change_id)
    return {"ok": True}


@router.put("/memory/saving")
def memory_saving(body: MemorySettings) -> dict:
    _try(manager.save_memory_settings, body.saving)
    return {"ok": True}


@router.put("/schedules")
def save_schedule(body: dict) -> dict:
    _try(manager.save_schedule, body)
    return {"ok": True}


@router.delete("/reminders/{reminder_id}")
def delete_reminder(reminder_id: str) -> dict:
    _try(manager.reminders.remove, reminder_id)
    return {"ok": True}


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str) -> dict:
    _try(manager.delete_schedule, schedule_id)
    return {"ok": True}
