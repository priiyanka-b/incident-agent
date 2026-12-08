from incident_agent.environment import reset_environment, send_traffic, set_fault
from incident_agent.tools import get_error_rate, get_recent_changes, search_logs

reset_environment()
print(get_recent_changes.invoke({"service": "checkout"}))

set_fault(error_rate=0.5, error_message="connection pool exhausted")
send_traffic(seconds=40)

print(get_error_rate.invoke({"service": "checkout"}))
print(search_logs.invoke({"service": "checkout", "minutes": 2}))