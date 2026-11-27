"""Voice communication: the parts that are independent of any one speech or intelligence provider.

- coordinator.py  decides who may speak and when, in a group call. Pure logic, no audio, no model: it is tested by simulation.
- layers.py       the split between what an agent says aloud (direct layer) and the work it does meanwhile (background layer), and what may be spoken.
- providers.py    interfaces for the audio transport, speech recognition, speech synthesis and (later) avatars. Each is configured on its own.

The meeting records, transcripts and notes are in app/services/meeting_service.py.
"""
