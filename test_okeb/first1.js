const numbers = [1, 2, 3, 4, 5];

// Inefficiency 1: Repeated array length access
for (let i = 0; i < numbers.length; i++) {
    console.log(numbers[i]);
}

// Inefficiency 2: Repeated array copying
let result = [];
for (let i = 0; i < 1000; i++) {
    result = result.concat([i]);
}

// Inefficiency 3: Repeated DOM access
for (let i = 0; i < 1000; i++) {
    document.getElementById("output").innerHTML += i;
}

// Inefficiency 4: Unnecessary computation inside loop
for (let i = 0; i < 1000; i++) {
    const value = Math.sqrt(100);
    console.log(value);
}

// Inefficiency 5: Repeated object creation
for (let i = 0; i < 1000; i++) {
    const config = {
        theme: "dark",
        language: "en",
        enabled: true
    };
    console.log(config.theme);
}

// Inefficiency 6: Using filter just to find one element
const users = [{id: 1}, {id: 2}, {id: 3}];
const selected = users.filter(user => user.id === 2)[0];
console.log(selected);