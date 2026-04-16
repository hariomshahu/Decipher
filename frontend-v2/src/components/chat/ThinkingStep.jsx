export default function ThinkingStep() {
  return (
    <div className="flex items-center gap-1.5 py-1 animate-fade-in">
      <div className="flex gap-[3px]">
        <span className="w-[5px] h-[5px] bg-gray-400 rounded-full animate-bounce [animation-delay:0ms]" />
        <span className="w-[5px] h-[5px] bg-gray-400 rounded-full animate-bounce [animation-delay:150ms]" />
        <span className="w-[5px] h-[5px] bg-gray-400 rounded-full animate-bounce [animation-delay:300ms]" />
      </div>
    </div>
  )
}
