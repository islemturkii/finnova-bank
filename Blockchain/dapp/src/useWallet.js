// MetaMask connection: account, network, connect, switch network, disconnect.
// MetaMask injects window.ethereum (EIP-1193). We follow its accountsChanged
// and chainChanged events, so switching account or network in MetaMask
// updates the DApp straight away.

import { useCallback, useEffect, useMemo, useState } from "react";
import { BrowserProvider } from "ethers";
import { LOCAL_CHAIN, errorMessage } from "./bank.js";

export function useWallet() {
  const ethereum = typeof window === "undefined" ? undefined : window.ethereum;
  const [account, setAccount] = useState(null);
  const [chainId, setChainId] = useState(null);
  const [checked, setChecked] = useState(!ethereum);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!ethereum) return;
    // eth_accounts does not open MetaMask: it only tells us if this site is already connected
    Promise.all([ethereum.request({ method: "eth_accounts" }), ethereum.request({ method: "eth_chainId" })])
      .then(([accounts, id]) => {
        setAccount(accounts[0] ?? null);
        setChainId(Number(id));
      })
      .catch(() => {})
      .finally(() => setChecked(true));

    const onAccounts = (accounts) => setAccount(accounts[0] ?? null);
    const onChain = (id) => setChainId(Number(id));
    ethereum.on?.("accountsChanged", onAccounts);
    ethereum.on?.("chainChanged", onChain);
    return () => {
      ethereum.removeListener?.("accountsChanged", onAccounts);
      ethereum.removeListener?.("chainChanged", onChain);
    };
  }, [ethereum]);

  const connect = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const accounts = await ethereum.request({ method: "eth_requestAccounts" });
      setAccount(accounts[0] ?? null);
      setChainId(Number(await ethereum.request({ method: "eth_chainId" })));
    } catch (e) {
      setError(e.code === -32002 ? "MetaMask is already asking you. Open MetaMask to answer." : errorMessage(e));
    } finally {
      setBusy(false);
    }
  }, [ethereum]);

  const switchNetwork = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      await ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: LOCAL_CHAIN.hexId }] });
    } catch (e) {
      if (e.code === 4902 || e.data?.originalError?.code === 4902) {
        // MetaMask does not know the network yet: add it (MetaMask asks the user)
        try {
          await ethereum.request({
            method: "wallet_addEthereumChain",
            params: [
              {
                chainId: LOCAL_CHAIN.hexId,
                chainName: LOCAL_CHAIN.name,
                rpcUrls: [LOCAL_CHAIN.rpcUrl],
                nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
              },
            ],
          });
        } catch (e2) {
          setError(errorMessage(e2));
        }
      } else {
        setError(errorMessage(e));
      }
    } finally {
      setBusy(false);
    }
  }, [ethereum]);

  const disconnect = useCallback(async () => {
    // removes this site's permission in MetaMask, so the next connect asks again
    try {
      await ethereum.request({ method: "wallet_revokePermissions", params: [{ eth_accounts: {} }] });
    } catch {
      // older MetaMask versions: just forget the account in the DApp
    }
    setAccount(null);
  }, [ethereum]);

  // a new provider for every network: ethers' BrowserProvider is bound to one chain
  const provider = useMemo(
    () => (ethereum && chainId ? new BrowserProvider(ethereum, chainId) : null),
    [ethereum, chainId],
  );

  return { hasMetaMask: Boolean(ethereum), checked, account, chainId, provider, busy, error, connect, switchNetwork, disconnect };
}
