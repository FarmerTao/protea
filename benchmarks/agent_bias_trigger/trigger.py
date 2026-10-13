"""Versioned pending-outcome trigger; source evidence and Dream inference stay separate."""
from .bias import canonical

POLICY='pending-outcome-v1'
QUESTION={'needs_dream':{'type':'noul',
 'instructions':'Is there any new evaluated experimental outcome or observed tool failure awaiting its first Dream reflection?',
 'criteria':{'true':'At least one new observed outcome awaits reflection.',
             'false':'No new observed outcome awaits reflection.'}}}

def pending_view(whole_episode):
    new=whole_episode['new_since_reflection']
    for key in ('slots','scored','failed','unused'):
        if type(new[key]) is not int or new[key]<0:
            raise ValueError('Invalid pending evidence count')
    if new['scored']+new['failed']+new['unused']!=new['slots']:
        raise ValueError('Pending outcome counts do not match the evidence window')
    # This is a cursor/evidence existence guard, not a semantic candidate veto.
    # Empty, already consumed and unattempted records cannot initiate learning.
    if new['scored']+new['failed']==0:
        return None
    view={'last_completed_dream':whole_episode['last_dream_action'] or 'none',
          'since_last_completed_dream':{'evaluated_outcomes':new['scored'],
                                       'observed_tool_failures':new['failed'],
                                       'unattempted_slots':new['unused'],
                                       'new_parameter_settings':new['new_parameter_settings']},
          'episode':{'round_columns':whole_episode['round_columns'],
                     'all_rounds':whole_episode['all_rounds'],
                     'admission_reasons':whole_episode['admission_reasons'],
                     'unresolved':whole_episode['unresolved']}}
    if len(canonical(view).encode())>2400:
        raise ValueError('Indivisible trigger input exceeds its budget; no truncation')
    return view
