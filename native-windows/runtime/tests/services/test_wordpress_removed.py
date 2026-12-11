from pathlib import Path
import json

from src.data_models import SchoolScheduleInput
from src.services.timetable_agent_control import control_schema, control_status, run_control_command, update_settings_payload
from src.services.action_catalog import allowed_ai_commands
from src.services.timetable_agent_instructions import build_timetable_agent_instruction_block

class MemoryManager:
    def __init__(self):
        self.saves=0
        self.data=SchoolScheduleInput.model_validate(dict(school_name='TEST',wordpress_publish=dict(enabled=True,site_url='https://example.invalid',page_id='10',username='legacy',application_password='PRIVATE_LEGACY_SECRET'),assistant_settings=dict(provider='codex',codex_admin_write=True,codex_allow_network=True)))
    def save_data(self,data):self.saves+=1;self.data=data
    def validate(self):return []


def test_removed_publisher_command_schema_and_ai_contract_have_no_wordpress():
    assert 'publish-wordpress' not in control_schema()['commands']
    assert 'publish-wordpress' not in allowed_ai_commands()
    assert 'wordpress' not in json.dumps(control_schema()).lower()
    assert 'wordpress' not in build_timetable_agent_instruction_block().lower()
    assert not (Path(__file__).resolve().parents[2]/'src/services/wordpress_publish.py').exists()
    result=run_control_command('publish-wordpress')
    assert result['status']=='error' and not result.get('saved')


def test_legacy_configuration_is_inert_and_status_does_not_disclose_it():
    manager=MemoryManager();before=manager.data.model_dump(mode='json');result=control_status(manager)
    assert 'wordpress' not in result and 'PRIVATE_LEGACY_SECRET' not in json.dumps(result)
    assert manager.data.model_dump(mode='json')==before and manager.saves==0


def test_legacy_settings_update_rejected_without_touching_codex_or_config():
    manager=MemoryManager();before=manager.data.model_dump(mode='json')
    result=update_settings_payload(dict(wordpress_publish=dict(enabled=True,application_password='NEW_PRIVATE')),state_manager=manager)
    assert result['status']=='error' and not result['saved'] and manager.saves==0
    assert manager.data.model_dump(mode='json')==before
    assert 'NEW_PRIVATE' not in json.dumps(result) and 'PRIVATE_LEGACY_SECRET' not in json.dumps(result)


def test_assistant_update_preserves_inert_config_and_other_integrations():
    manager=MemoryManager();legacy=manager.data.wordpress_publish.model_dump(mode='json')
    assistant=manager.data.assistant_settings.model_dump(mode='json');assistant['codex_allow_network']=False
    result=update_settings_payload(dict(assistant_settings=assistant),state_manager=manager)
    assert result['status']=='ok' and result['saved']
    assert manager.data.wordpress_publish.model_dump(mode='json')==legacy
    assert manager.data.assistant_settings.provider=='codex_sdk_auth0' and manager.data.assistant_settings.codex_admin_write is True
    assert manager.data.assistant_settings.codex_allow_network is False
