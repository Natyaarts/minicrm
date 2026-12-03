import React from 'react';

const isSmartflo = (interaction) => interaction?.telephony_provider === 'SMARTFLO';

/** Small "Smartflo" tag for calls logged by Tata Smartflo (nothing for any other interaction). */
export default function SmartfloInteractionBadge({ interaction }) {
    if (!isSmartflo(interaction)) return null;
    return (
        <span
            title="Call made through Tata Smartflo; status, duration and recording come from Smartflo"
            className="ml-1.5 px-1.5 py-0.5 text-[9px] font-bold tracking-wide uppercase rounded bg-indigo-50 text-indigo-600 border border-indigo-100 align-middle"
        >
            Smartflo
        </span>
    );
}

/** Player for a Smartflo recording (recording_url is a signed absolute link to /api/telephony/.../recording/). */
export function SmartfloRecordingPlayer({ interaction }) {
    if (!isSmartflo(interaction) || !interaction.recording_url || interaction.audio_recording) return null;
    return (
        <div className="mt-2">
            <audio preload="none" controls className="h-8 w-full max-w-xs" src={interaction.recording_url}>
                Your browser does not support the audio element.
            </audio>
        </div>
    );
}
