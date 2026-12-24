import math

numbers = list(range(1000))

# Inefficiency 1: Recalculating len() in every iteration
for i in range(len(numbers)):
    print(numbers[i])

# Inefficiency 2: Repeated string concatenation
result = ""
for i in range(1000):
    result += "OASIS"

# Inefficiency 3: Repeated computation inside loop
for i in range(1000):
    value = math.sqrt(100)
    print(value)

# Inefficiency 4: Using list concatenation instead of append
result_list = []
for i in range(1000):
    result_list = result_list + [i]

# Inefficiency 5: Unnecessary list creation using map
squares = list(map(lambda x: x * x, numbers))

# Inefficiency 6: Using a list when only iteration is required
large_data = [x * 2 for x in range(1000000)]
for item in large_data:
    print(item)

# Inefficiency 7: Repeated dictionary key lookup
data = {"name": "OASIS", "version": 1}
for i in range(1000):
    print(data["name"])

# Inefficiency 8: Using a loop instead of built-in sum
total = 0
for num in numbers:
    total += num

# Inefficiency 9: Nested loops for duplicate checking
items = list(range(1000))
duplicates = []
for i in range(len(items)):
    for j in range(i + 1, len(items)):
        if items[i] == items[j]:
            duplicates.append(items[i])

# Inefficiency 10: Repeated file opening
for i in range(100):
    with open("data.txt", "r") as file:
        content = file.read()

# Inefficiency 11: Repeated object creation
for i in range(1000):
    temp = {"theme": "dark", "enabled": True}
    print(temp["theme"])

# Inefficiency 12: Using filter to find one element
users = [{"id": 1}, {"id": 2}, {"id": 3}]
selected = list(filter(lambda user: user["id"] == 2, users))[0]
print(selected)