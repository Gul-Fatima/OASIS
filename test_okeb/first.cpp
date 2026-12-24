#include <iostream>
#include <vector>
#include <string>
#include <cmath>
using namespace std;

int main() {
    vector<int> numbers = {1, 2, 3, 4, 5};

    // Inefficiency 1: Recalculating size() in every iteration
    for (int i = 0; i < numbers.size(); i++) {
        cout << numbers[i] << endl;
    }

    // Inefficiency 2: Repeated string concatenation
    string result = "";
    for (int i = 0; i < 1000; i++) {
        result = result + "OASIS";
    }

    // Inefficiency 3: Unnecessary repeated calculation
    for (int i = 0; i < 1000; i++) {
        double value = sqrt(100.0);
        cout << value << endl;
    }

    // Inefficiency 4: Passing vector by value (copying)
    auto printVector = [](vector<int> data) {
        for (int x : data)
            cout << x << " ";
    };
    printVector(numbers);

    // Inefficiency 5: Using endl repeatedly (flushes output)
    for (int i = 0; i < 100; i++) {
        cout << i << endl;
    }

    return 0;
}