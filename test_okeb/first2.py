import math

numbers = list(range(1000))

# Inefficiency 1: Recalculating len() in every iteration
for number in numbers:
    print(number)

# Inefficiency 2: Repeated string concatenation
result = "".join(["OASIS" for _ in range(1000)])

# Inefficiency 3: Repeated computation inside loop
value = math.sqrt(100)
for i in range(1000):
    print(value)

# Inefficiency 4: Using list concatenation instead of append
result_list = []
for i in range(1000):
    result_list.append(i)

# Inefficiency 5: Unnecessary list creation using map
squares = [x * x for x in numbers]

# Inefficiency 6: Using a list when only iteration is required
large_data = (x * 2 for x in range(1000000))
for item in large_data:
    print(item)

# Inefficiency 7: Repeated dictionary key lookup
data = {"name": "OASIS", "version": 1}
name_value = data["name"]
for i in range(1000):
    print(name_value)

# Inefficiency 8: Using a loop instead of built-in sum
total = sum(numbers)

# Inefficiency 9: Nested loops for duplicate checking
items = list(range(1000))
duplicates = []
seen = set()
for item in items:
    if item in seen:
        duplicates.append(item)
    else:
        seen.add(item)

# Inefficiency 10: Repeated file opening
for i in range(100):
    with open("data.txt", "r") as file:
        content = file.read()

# Inefficiency 11: Repeated object creation
temp = {"theme": "dark", "enabled": True}
for i in range(1000):
    print(temp["theme"])

# Inefficiency 12: Using filter to find one element
users = [{"id": 1}, {"id": 2}, {"id": 3}]
selected = next((user for user in users if user["id"] == 2), None)
print(selected)