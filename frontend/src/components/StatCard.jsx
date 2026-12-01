
function StatCard({ title, value, note, icon: Icon }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-5 transition-colors dark:border-slate-700 dark:bg-slate-900">
      <div className="flex items-center justify-between">
        <p className="text-sm font-medium text-slate-500 dark:text-slate-400">
          {title}
        </p>

        <div className="rounded-md bg-blue-50 p-2.5 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300">
          <Icon size={19} />
        </div>
      </div>

      <h3 className="mt-4 text-2xl font-semibold tracking-tight text-slate-900 dark:text-slate-100">
        {value}
      </h3>

      <p className="mt-1 text-xs text-slate-400 dark:text-slate-500">
        {note}
      </p>
    </div>
  );
}

export default StatCard;
