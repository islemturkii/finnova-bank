// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Remix "Solidity Unit Testing" plugin. These two imports are provided by Remix.
import "remix_tests.sol";
import "remix_accounts.sol";
import "../contracts/FinNovaBank.sol";

/// Tests run in the order they are written and share one FinNovaBank, so the
/// balances carry over from one test to the next (like the demo script).
/// This test contract is the customer: it deposits, withdraws and transfers.
contract FinNovaBankTest {
    FinNovaBank bank;
    address receiver;

    uint256 constant ONE_ETH = 1 ether;

    function beforeAll() public {
        bank = new FinNovaBank();
        receiver = TestsAccounts.getAccount(1);
    }

    /// Needed so that withdraw() can send ETH back to this test contract.
    receive() external payable {}

    function startsEmpty() public {
        Assert.equal(bank.checkBalance(), 0, "New account should have 0 balance");
        Assert.equal(bank.totalDeposits(), 0, "Bank should start with 0 deposits");
    }

    /// #value: 5000000000000000000
    function depositAddsToBalance() public payable {
        Assert.equal(msg.value, 5 * ONE_ETH, "Test should receive 5 ETH to deposit");
        bank.deposit{value: msg.value}();
        Assert.equal(bank.checkBalance(), 5 * ONE_ETH, "Balance should be 5 ETH after deposit");
        Assert.equal(bank.totalDeposits(), 5 * ONE_ETH, "Total deposits should be 5 ETH");
        Assert.equal(bank.contractBalance(), 5 * ONE_ETH, "Contract should hold 5 ETH");
    }

    function depositOfZeroFails() public {
        try bank.deposit{value: 0}() {
            Assert.ok(false, "Deposit of 0 should revert");
        } catch Error(string memory reason) {
            Assert.equal(reason, "Deposit must be more than 0", "Wrong error message");
        }
    }

    function withdrawLowersBalance() public {
        uint256 walletBefore = address(this).balance;
        bank.withdraw(ONE_ETH);
        Assert.equal(bank.checkBalance(), 4 * ONE_ETH, "Balance should be 4 ETH after withdrawing 1");
        Assert.equal(address(this).balance, walletBefore + ONE_ETH, "Wallet should get the 1 ETH back");
        Assert.equal(bank.contractBalance(), 4 * ONE_ETH, "Contract should hold 4 ETH");
    }

    function withdrawMoreThanBalanceFails() public {
        try bank.withdraw(10 * ONE_ETH) {
            Assert.ok(false, "Withdrawing more than the balance should revert");
        } catch Error(string memory reason) {
            Assert.equal(reason, "Insufficient balance", "Wrong error message");
        }
        Assert.equal(bank.checkBalance(), 4 * ONE_ETH, "Balance should not change after a failed withdraw");
    }

    function transferMovesBalance() public {
        bank.transfer(receiver, 1.5 ether);
        Assert.equal(bank.checkBalance(), 2.5 ether, "Sender should have 2.5 ETH after transfer");
        Assert.equal(bank.balanceOf(receiver), 1.5 ether, "Receiver should have 1.5 ETH");
        Assert.equal(bank.totalDeposits(), 4 * ONE_ETH, "Transfer should not change total deposits");
        Assert.equal(bank.contractBalance(), 4 * ONE_ETH, "Transfer should not move ETH out of the bank");
    }

    function transferMoreThanBalanceFails() public {
        try bank.transfer(receiver, 100 * ONE_ETH) {
            Assert.ok(false, "Transferring more than the balance should revert");
        } catch Error(string memory reason) {
            Assert.equal(reason, "Insufficient balance", "Wrong error message");
        }
    }

    function transferToZeroAddressFails() public {
        try bank.transfer(address(0), ONE_ETH) {
            Assert.ok(false, "Transfer to the zero address should revert");
        } catch Error(string memory reason) {
            Assert.equal(reason, "Invalid receiver address", "Wrong error message");
        }
    }

    function transferToYourselfFails() public {
        try bank.transfer(address(this), ONE_ETH) {
            Assert.ok(false, "Transfer to yourself should revert");
        } catch Error(string memory reason) {
            Assert.equal(reason, "Cannot transfer to yourself", "Wrong error message");
        }
    }

    function totalsMatchContractEth() public {
        Assert.equal(bank.totalDeposits(), bank.contractBalance(), "Sum of balances should equal ETH held");
    }
}
