from django.urls import path

from .views import (ActiveCallView, CallNotesView, CallRecordingView, ClickToCallView, CreateLeadFromCallView, SmartfloWebhookView,
                    TelephonyConfigView, UnmatchedCallsView)
from .views_agents import (AgentChangesView, AgentDeleteCheckView, AgentDetailView, AgentListCreateView,
                           AgentToggleView, EligibleUsersView)

urlpatterns = [
    path('agents/', AgentListCreateView.as_view(), name='telephony_agents'),
    path('agents/eligible-users/', EligibleUsersView.as_view(), name='telephony_agents_eligible_users'),
    path('agents/changes/', AgentChangesView.as_view(), name='telephony_agents_changes'),
    path('agents/<int:pk>/', AgentDetailView.as_view(), name='telephony_agent_detail'),
    path('agents/<int:pk>/toggle/', AgentToggleView.as_view(), name='telephony_agent_toggle'),
    path('agents/<int:pk>/delete-check/', AgentDeleteCheckView.as_view(), name='telephony_agent_delete_check'),
    path('click-to-call/', ClickToCallView.as_view(), name='telephony_click_to_call'),
    path('smartflo/webhook/', SmartfloWebhookView.as_view(), name='telephony_smartflo_webhook'),
    path('config/', TelephonyConfigView.as_view(), name='telephony_config'),
    path('active-call/', ActiveCallView.as_view(), name='telephony_active_call'),
    path('calls/unmatched/', UnmatchedCallsView.as_view(), name='telephony_unmatched_calls'),
    path('calls/<int:call_id>/create-lead/', CreateLeadFromCallView.as_view(), name='telephony_create_lead'),
    path('calls/<int:call_id>/notes/', CallNotesView.as_view(), name='telephony_call_notes'),
    path('calls/<int:call_id>/recording/', CallRecordingView.as_view(), name='telephony_call_recording'),
]
