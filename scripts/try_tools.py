from incident_agent.tools import get_error_rate
from incident_agent.tools import search_logs

print(get_error_rate.invoke({"service": "checkout"}))
print(get_error_rate.invoke({"service": "nosuchservice"}))
print(get_error_rate.invoke({"service": 'x"} or vector(1) #'}))

print(search_logs.invoke({"service": "checkout"}))
print(search_logs.invoke({"service": "checkout", "level": "INFO", "minutes": 2}))
print(search_logs.invoke({"service": "checkout", "level": "DEBUG"}))