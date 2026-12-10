import React from 'react';

export const PageSkeleton: React.FC<{ label?: string }> = ({
  label = 'Loading workspace...',
}) => (
  <div
    className="mx-auto w-full max-w-7xl animate-pulse space-y-5 p-4 sm:p-6"
    role="status"
    aria-label={label}
  >
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="space-y-2">
        <div className="h-6 w-52 rounded-lg bg-slate-200" />
        <div className="h-4 w-72 rounded-md bg-slate-100" />
      </div>
      <div className="h-10 w-36 rounded-xl bg-slate-200" />
    </div>
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      {[0, 1, 2, 3].map((idx) => (
        <div key={idx} className="h-24 rounded-2xl border border-slate-200 bg-white p-4">
          <div className="h-3 w-20 rounded bg-slate-200" />
          <div className="mt-4 h-6 w-28 rounded bg-slate-200" />
        </div>
      ))}
    </div>
    <div className="h-64 rounded-2xl border border-slate-200 bg-white p-5">
      <div className="h-4 w-40 rounded bg-slate-200" />
      <div className="mt-4 space-y-3">
        <div className="h-9 rounded-lg bg-slate-100" />
        <div className="h-9 rounded-lg bg-slate-100" />
        <div className="h-9 rounded-lg bg-slate-100" />
      </div>
    </div>
  </div>
);
