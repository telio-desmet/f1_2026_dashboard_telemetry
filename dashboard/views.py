from django.http import JsonResponse
from django.shortcuts import render

from .telemetry import STATE


def index(request):
    return render(request, "dashboard/index.html", {"state": STATE.snapshot()})


def api_state(request):
    return JsonResponse(STATE.snapshot())
