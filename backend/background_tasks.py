"""
Background Task Manager for Document Indexing

This module provides:
1. A task manager that runs indexing in background threads
2. Task status tracking (in-memory + S3 persistence)
3. Thread-safe operations for concurrent access
"""

import threading
import time
import json
import uuid
from datetime import datetime
from typing import Dict, Optional, Any, Callable
from collections import defaultdict

# Thread-safe task storage
_tasks: Dict[str, Dict] = {}
_tasks_lock = threading.Lock()

# Active indexing tasks per project (to prevent duplicates)
_active_project_tasks: Dict[str, str] = {}
_active_lock = threading.Lock()


class TaskStatus:
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


def create_task(project_id: str, task_type: str = "indexing") -> str:
    """
    Create a new background task.
    
    Returns:
        task_id: Unique identifier for the task
    """
    task_id = str(uuid.uuid4())[:12]
    
    with _tasks_lock:
        _tasks[task_id] = {
            "task_id": task_id,
            "project_id": project_id,
            "task_type": task_type,
            "status": TaskStatus.PENDING,
            "progress": {
                "current_doc": 0,
                "total_docs": 0,
                "current_doc_name": "",
                "current_chunk": 0,
                "total_chunks": 0,
                "documents_completed": 0,
                "percentage": 0,
                "message": "Starting..."
            },
            "result": None,
            "error": None,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "completed_at": None
        }
    
    # Mark this project as having an active task
    with _active_lock:
        _active_project_tasks[project_id] = task_id
    
    return task_id


def get_task(task_id: str) -> Optional[Dict]:
    """Get task status by ID"""
    with _tasks_lock:
        return _tasks.get(task_id, {}).copy() if task_id in _tasks else None


def get_active_task_for_project(project_id: str) -> Optional[Dict]:
    """Get the active task for a project, if any"""
    with _active_lock:
        task_id = _active_project_tasks.get(project_id)
    
    if task_id:
        task = get_task(task_id)
        # Only return if task is still running
        if task and task.get("status") in [TaskStatus.PENDING, TaskStatus.RUNNING]:
            return task
        else:
            # Clean up completed task reference
            with _active_lock:
                if _active_project_tasks.get(project_id) == task_id:
                    del _active_project_tasks[project_id]
    return None


def update_task(task_id: str, **updates) -> bool:
    """Update task status and progress"""
    with _tasks_lock:
        if task_id not in _tasks:
            return False
        
        task = _tasks[task_id]
        
        # Update progress if provided
        if "progress" in updates:
            task["progress"].update(updates.pop("progress"))
        
        # Update other fields
        for key, value in updates.items():
            task[key] = value
        
        task["updated_at"] = datetime.now().isoformat()
        
        # Mark completion time
        if task["status"] in [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED]:
            task["completed_at"] = datetime.now().isoformat()
            # Remove from active tasks
            project_id = task.get("project_id")
            if project_id:
                with _active_lock:
                    if _active_project_tasks.get(project_id) == task_id:
                        del _active_project_tasks[project_id]
        
        return True


def cancel_task(task_id: str) -> bool:
    """Cancel a running task"""
    with _tasks_lock:
        if task_id not in _tasks:
            return False
        
        task = _tasks[task_id]
        if task["status"] in [TaskStatus.PENDING, TaskStatus.RUNNING]:
            task["status"] = TaskStatus.CANCELLED
            task["updated_at"] = datetime.now().isoformat()
            task["completed_at"] = datetime.now().isoformat()
            
            # Remove from active tasks
            project_id = task.get("project_id")
            if project_id:
                with _active_lock:
                    if _active_project_tasks.get(project_id) == task_id:
                        del _active_project_tasks[project_id]
            return True
        return False


def is_task_cancelled(task_id: str) -> bool:
    """Check if a task has been cancelled"""
    with _tasks_lock:
        task = _tasks.get(task_id)
        return task is not None and task.get("status") == TaskStatus.CANCELLED


def run_in_background(func: Callable, task_id: str, *args, **kwargs):
    """
    Run a function in a background thread.
    The function should accept task_id as first argument.
    """
    def wrapper():
        try:
            update_task(task_id, status=TaskStatus.RUNNING)
            result = func(task_id, *args, **kwargs)
            if not is_task_cancelled(task_id):
                update_task(task_id, status=TaskStatus.COMPLETED, result=result)
        except Exception as e:
            import traceback
            traceback.print_exc()
            update_task(task_id, status=TaskStatus.FAILED, error=str(e))
    
    thread = threading.Thread(target=wrapper, daemon=True)
    thread.start()
    return thread


def cleanup_old_tasks(max_age_hours: int = 24):
    """Remove completed tasks older than max_age_hours"""
    cutoff = datetime.now().timestamp() - (max_age_hours * 3600)
    
    with _tasks_lock:
        to_remove = []
        for task_id, task in _tasks.items():
            if task["status"] in [TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED]:
                completed_at = task.get("completed_at")
                if completed_at:
                    try:
                        completed_ts = datetime.fromisoformat(completed_at).timestamp()
                        if completed_ts < cutoff:
                            to_remove.append(task_id)
                    except:
                        pass
        
        for task_id in to_remove:
            del _tasks[task_id]
    
    return len(to_remove)


# Export all
__all__ = [
    'TaskStatus',
    'create_task',
    'get_task',
    'get_active_task_for_project',
    'update_task',
    'cancel_task',
    'is_task_cancelled',
    'run_in_background',
    'cleanup_old_tasks'
]









