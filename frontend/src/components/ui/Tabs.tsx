import { useState, type ReactNode } from 'react'
import './Tabs.css'

export interface TabItem {
  key: string
  label: string
  content: ReactNode
}

export function Tabs({ items, defaultKey }: { items: TabItem[]; defaultKey?: string }) {
  const [active, setActive] = useState(defaultKey ?? items[0]?.key)
  const activeItem = items.find((item) => item.key === active) ?? items[0]

  return (
    <div className="ui-tabs">
      <div className="ui-tabs-list" role="tablist">
        {items.map((item) => (
          <button
            key={item.key}
            role="tab"
            aria-selected={item.key === active}
            className={`ui-tab-button ${item.key === active ? 'ui-tab-active' : ''}`}
            onClick={() => setActive(item.key)}
          >
            {item.label}
          </button>
        ))}
      </div>
      <div className="ui-tab-panel" role="tabpanel">
        {activeItem?.content}
      </div>
    </div>
  )
}
